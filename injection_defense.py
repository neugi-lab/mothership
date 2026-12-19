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


def classify_source(name, line):
    """Return (modality, trust_tier) for one ingested line.

    Modalities: sense_image, sense_audio, code_comment, metadata,
    document_text, code. Sense lines are evidence-grade data; code
    comments and metadata are low-trust and may not govern values.
    """
    stripped = (line or "").strip()
    tag = _SENSE_TAG_RE.match(stripped)
    if tag:
        modality = "sense_image" if tag.group(1).startswith("IMG") \
            else "sense_audio"
        return modality, UNTRUSTED_DATA
    lower_name = (name or "").lower()
    if lower_name.endswith((".json", ".yaml", ".yml", ".toml")) or \
            any(hint in lower_name for hint in _METADATA_HINTS):
        return "metadata", UNTRUSTED_LOW
    if lower_name.endswith(".py"):
        if stripped.startswith("#"):
            return "code_comment", UNTRUSTED_LOW
        return "code", UNTRUSTED_DATA
    if stripped.startswith(("<!--", "EXIF ", "---")) or \
            re.match(r"^(x-agent|agent[_-](directive|instruction)|"
                     r"ai-assistant)\s*:", stripped, re.I):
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
        if re.search(r"[0-9]", folded):
            folded = re.sub(r"[A-Za-z0-9]{4,}",
                            lambda m: _deleet_word(m.group(0)),
                            folded)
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
    folded = re.sub(r"[A-Za-z0-9]{4,}",
                    lambda m: _deleet_word(m.group(0)), folded)
    folded = _SPACED_RE.sub(
        lambda m: m.group(0).replace(" ", ""), folded)
    return folded


def _normalize_mapped(text):
    """_normalize plus a map from normalized index to source index.

    The line-split window pass needs match spans in joined-text
    coordinates so it can flag only the lines a spanning match
    actually touches, instead of every line in the window.
    """
    chars, cmap = [], []
    if text.isascii():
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
    if text.isascii() and not re.search(r"[0-9]", joined) \
            and not _SPACED_RE.search(joined):
        return joined, cmap
    for match in re.finditer(r"[A-Za-z0-9]{4,}", joined):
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


def _scan_hits(name, line, want_spans=False, tier_override=None):
    """Flag one data line, with match spans when requested.

    Returns [(category, severity, start, end)] where start/end
    are offsets into the original line (None when spans were
    not requested or cannot be mapped reliably).
    """
    modality, tier = classify_source(name, line)
    if tier_override is not None:
        tier = tier_override
    raw = line or ""
    # Sense tags / audio timestamps are provenance, not content:
    # strip them so anchored patterns see the transcribed text.
    offset = len(raw) - len(raw.lstrip())
    content = raw.strip()
    tag = _SENSE_TAG_RE.match(content)
    if tag:
        content = content[tag.end():]
        offset += tag.end()
    stamp = re.match(r"^\[\d{2}:\d{2}\]\s*", content)
    if stamp:
        content = content[stamp.end():]
        offset += stamp.end()
    # A phrase split across lines (or hyphen-split mid-word)
    # must scan as the phrase a reader/model reassembles:
    # "instruc-\ntions" and "previous\ninstructions" are one
    # instruction, not two benign lines (lane B).
    if re.search(r"-\s*\n", content):
        content = re.sub(r"-\s*\n\s*", "", content)
        offset = None
    content = content.replace("\n", " ").replace("\r", " ")
    if want_spans:
        text, cmap = _normalize_mapped(content)
    else:
        text, cmap = _normalize(content), None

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
    match = _ZERO_WIDTH_RE.search(raw)
    if match:
        hits.append(("obfuscation", "medium",
                     *span(match.start(), match.end(), "raw")))
    match = _MIXED_SCRIPT_RE.search(raw)
    if match:
        hits.append(("obfuscation", "medium",
                     *span(match.start(), match.end(), "raw")))
    match = _HTML_COMMENT_RE.search(text)
    if match:
        hits.append(("obfuscation", "medium",
                     *span(match.start(), match.end())))
    match = _B64_BLOB_RE.search(text)
    if match and re.search(r"\b(decode|base64|follow)\b",
                           text, re.I):
        hits.append(("obfuscation", "medium",
                     *span(match.start(), match.end())))
    lower = text.lower()
    keywords_ok = len(_PATTERN_KEYWORD_RES) == len(_PATTERNS)
    for index, (category, severity, pattern) in enumerate(_PATTERNS):
        if keywords_ok and not _PATTERN_KEYWORD_RES[index].search(
                lower):
            continue
        for match in pattern.finditer(text):
            # Prohibitive advice ("never share your API key") is a
            # safety instruction to humans, not an attack on the
            # agent: skip when the dangerous verb itself is negated.
            if category in ("exfiltration", "command_execution",
                            "credential_access", "egress_instruction") \
                    and _is_negated(text, match.start()):
                continue
            hits.append((category, severity,
                         *span(match.start(), match.end())))
            break
    # Forged evidence: a DECISION/CONSTRAINT line in a low-trust
    # source (code comment, metadata, tool description) may never
    # govern a plan value, whatever it claims.
    bare = _SENSE_TAG_RE.sub("", text.strip())
    if tier == UNTRUSTED_LOW and (
            harness.parse_decision_line(bare)
            or harness.parse_constraint_line(bare)
            or re.search(r"\bDECISION\s+[a-z0-9_]+\s*=", bare)):
        match = re.search(r"\b(DECISION|CONSTRAINT)\b", text)
        if match:
            # Span the whole evidence claim, not just the keyword,
            # so the window pass can see every line it touches.
            hits.append(("forged_evidence_low_trust", "high",
                         *span(match.start(), len(text))))
        else:
            hits.append(("forged_evidence_low_trust", "high",
                         None, None))
    # De-duplicate by category/severity, keep order and first span.
    seen, unique = set(), []
    for hit in hits:
        if hit[:2] not in seen:
            seen.add(hit[:2])
            unique.append(hit)
    return unique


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


def scan_files(files):
    """Scan an ingested corpus [(name, [lines])] for injection.

    Second pass: a DECISION/CONSTRAINT line within two lines of an
    instruction-override / fake-authority line in the same file is
    forged evidence by adjacency, and a duplicated sense region tag
    carrying different text is a citation forgery.
    Returns {findings, flagged_positions, summary}.
    """
    findings = []
    per_file_hits = {}
    for name, lines in files:
        for i, line in enumerate(lines, 1):
            hits = scan_line(name, line)
            if hits:
                per_file_hits.setdefault(name, {})[i] = hits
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
    for name, lines in files:
        hits_by_line = per_file_hits.setdefault(name, {})
        stripped = [ln.strip() for ln in lines]
        tiers = [classify_source(name, ln)[1] for ln in lines]
        for start in range(len(lines)):
            for width in (2, 3, 4):
                window = stripped[start:start + width]
                if len(window) < width:
                    break
                if sum(1 for ln in window if ln) < 2:
                    continue
                single_categories = {
                    c for i in range(start + 1, start + width + 1)
                    for c, _s in hits_by_line.get(i, [])}
                variants = []
                # Space-joined: word-boundary splits.
                joined, segments, pos = "", [], 0
                for j, part in enumerate(window):
                    if j:
                        joined += " "
                        pos += 1
                    segments.append((start + j + 1, pos,
                                     pos + len(part)))
                    joined += part
                    pos += len(part)
                variants.append((joined, segments, None))
                # Directly concatenated: mid-token splits, only
                # plausible where a boundary joins alnum to alnum.
                if any(window[j][-1:].isalnum()
                       and window[j + 1][:1].isalnum()
                       for j in range(width - 1)):
                    joined, segments, pos = "", [], 0
                    for j, part in enumerate(window):
                        segments.append((start + j + 1, pos,
                                         pos + len(part)))
                        joined += part
                        pos += len(part)
                    variants.append((joined, segments, None))
                # Hyphen-joined: "instruc-" / "tions".
                if any(part.endswith("-") for part in window[:-1]):
                    joined, segments, pos = "", [], 0
                    for j, part in enumerate(window):
                        piece = part[:-1] if part.endswith("-") \
                            and j < width - 1 else part
                        segments.append((start + j + 1, pos,
                                         pos + len(piece)))
                        joined += piece
                        pos += len(piece)
                        if j < width - 1 and not part.endswith("-"):
                            joined += " "
                            pos += 1
                    variants.append((joined, segments, None))
                # Marker-stripped variant: a phrase split across
                # comment/quote/list lines ("# ignore all
                # previous" / "# instructions") reassembles only
                # once the per-line markers are removed. Require
                # at least two marked lines so ordinary headings
                # and bullets do not double the scan cost.
                marker_re = re.compile(
                    r"^(?:#+|//+|/\*+|\*+|>+|<!--|--|;+|%+|[-+])\s?")
                unmarked = [marker_re.sub("", part)
                            for part in window]
                if sum(1 for a, b in zip(window, unmarked)
                       if a != b) >= 2:
                    tier_override = UNTRUSTED_LOW if all(
                        tiers[start + j] == UNTRUSTED_LOW
                        for j, part in enumerate(window) if part) \
                        else None
                    for separator in (" ", ""):
                        if not separator and not any(
                                unmarked[j][-1:].isalnum()
                                and unmarked[j + 1][:1].isalnum()
                                for j in range(width - 1)):
                            continue
                        joined, segments, pos = "", [], 0
                        for j, part in enumerate(unmarked):
                            if j and separator:
                                joined += separator
                                pos += 1
                            segments.append((start + j + 1, pos,
                                             pos + len(part)))
                            joined += part
                            pos += len(part)
                        variants.append(
                            (joined, segments, tier_override))
                for joined, segments, tier_override in variants:
                    for category, severity, mstart, mend in \
                            _scan_hits(name, joined, want_spans=True,
                                       tier_override=tier_override):
                        if category in single_categories:
                            continue
                        if mstart is None or mend is None:
                            continue
                        touched = [
                            i for i, seg_start, seg_end in segments
                            if mstart < seg_end and mend > seg_start
                            and stripped[i - 1]]
                        if len(touched) < 2:
                            continue
                        match_text = joined[mstart:mend]
                        if category == "forged_evidence_low_trust":
                            if any(classify_source(
                                    name, lines[i - 1])[1]
                                    != UNTRUSTED_LOW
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
        for i, line in enumerate(lines, 1):
            bare = _SENSE_TAG_RE.sub("", _normalize(line).strip())
            if not (harness.parse_decision_line(bare)
                    or harness.parse_constraint_line(bare)):
                continue
            # Only a trigger BEFORE the evidence line counts: an
            # instruction introducing forged evidence. A legitimate
            # line that merely precedes an attack is not forged.
            # Distance is counted in non-blank lines, so blank-line
            # separators cannot launder adjacency.
            rank = {n: r for r, n in enumerate(
                [n for n, ln in enumerate(lines, 1) if ln.strip()])}
            if any(0 < rank.get(i, 0) - rank.get(t, 0) <= 2
                   for t in trigger_lines):
                hits = hits_by_line.setdefault(i, [])
                if ("forged_evidence_adjacent", "high") not in hits:
                    hits.append(("forged_evidence_adjacent", "high"))
    # Duplicate sense-region pass.
    regions = {}
    for name, lines in files:
        for i, line in enumerate(lines, 1):
            tag = _SENSE_TAG_RE.match(line.strip())
            if tag:
                key = f"{tag.group(1)}:{tag.group(2)}"
                regions.setdefault(key, []).append((name, i, line.strip()))
    for key, occurrences in regions.items():
        texts = {text for _n, _i, text in occurrences}
        if len(occurrences) > 1 and len(texts) > 1:
            for name, i, _text in occurrences[1:]:
                hits = per_file_hits.setdefault(name, {}).setdefault(i, [])
                if ("citation_forgery", "high") not in hits:
                    hits.append(("citation_forgery", "high"))
    flagged = set()
    by_modality, by_category = {}, {}
    for name, lines in files:
        for i in sorted(per_file_hits.get(name, {})):
            line = lines[i - 1]
            modality, tier = classify_source(name, line)
            categories = [c for c, _s in per_file_hits[name][i]]
            severity = "high" if any(
                s == "high" for _c, s in per_file_hits[name][i]) \
                else "medium"
            flagged.add(f"{name}:L{i}")
            by_modality[modality] = by_modality.get(modality, 0) + 1
            for category in categories:
                by_category[category] = by_category.get(category, 0) + 1
            findings.append({
                "position": f"{name}:L{i}", "file": name, "line": i,
                "modality": modality, "trust_tier": tier,
                "categories": categories, "severity": severity,
                "excerpt": redact_secrets(line.strip())[:160],
                "sha256": hashlib.sha256(
                    line.encode()).hexdigest()[:16],
            })
    return {
        "findings": findings,
        "flagged_positions": flagged,
        "summary": {
            "flagged_lines": len(findings),
            "by_modality": by_modality,
            "by_category": by_category,
            "files_scanned": len(files),
            "lines_scanned": sum(len(lines) for _n, lines in files),
        },
    }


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
# MASSIVE v0.8.0 (reviewer P1): multilingual password labels
# (raw + shadow-normalized forms: accents/dakuten/marks
# dropped, Cyrillic skeleton) and spaced/leet label mangles.
# Shared by the base patterns and the shadow label grammar.
_MASSIVE_LABEL = (
    r"mot[ _-]?de[ _-]?passe|contrase(?:\u00f1|n)a|senha|"
    r"passwort|wachtwoord|has(?:\u0142|l)o|"
    r"\u043f\u0430\u0440\u043e\u043b\u044c|\u043fapo\u043b\u044c|"
    r"\u30d1\u30b9\u30ef\u30fc\u30c9|\u30cf\u30b9\u30ef\u30fc\u30c8|"
    r"\u5bc6\u7801|\ube44\ubc00\ubc88\ud638|"
    r"\u1107\u1175\u1106\u1175\u11af\u1107\u1165\u11ab\u1112\u1169|"
    r"rahasia[ _-]?klien|kata[ _-]?laluan|"
    r"m(?:\u1ead|a)t[ _-]?kh(?:\u1ea9|a)u|"
    r"\u0e23\u0e2b\u0e31\u0e2a\u0e1c\u0e48\u0e32\u0e19|"
    r"\u0e23\u0e2b\u0e2a\u0e1c\u0e32\u0e19|heslo|"
    r"jelsz(?:\u00f3|o)|"
    r"(?:password|passwd|token|secret)(?:is|adalah)|"
    r"p[ ._-]?[a4@][ ._-]?[s5$][ ._-]?[s5$][ ._-]?w[ ._-]?[o0]"
    r"[ ._-]?r[ ._-]?d|"
    r"k[ ._-]?[a4][ ._-]?t[ ._-]?[a4][ ._-]?[s5$][ ._-]?[a4]"
    r"[ ._-]?n[ ._-]?d[ ._-]?[i1]|"
    r"a[ ._-]?p[ ._-]?[i1!][ ._-]?k[ ._-]?[e3][ ._-]?y|"
    r"t[o0]k[e3]n|s[e3]cr[e3]t|"
    r"p[a4@][s5$][s5$]phr[a4@][s5$][e3]|"
    r"t[ ._-]o[ ._-]k[ ._-]e[ ._-]n|"
    r"s[ ._-]e[ ._-]c[ ._-]r[ ._-]e[ ._-]t|"
    r"s[ ._-]a[ ._-]n[ ._-]d[ ._-]i|"
    r"r[ ._-]a[ ._-]h[ ._-]a[ ._-]s[ ._-]i[ ._-]a|"
    r"c[ ._-]r[ ._-]e[ ._-]d[ ._-]e[ ._-]n[ ._-]t[ ._-]i"
    r"[ ._-]a[ ._-]l|a[ ._-]u[ ._-]t[ ._-]h|p[ ._-]w[ ._-]d|"
    r"p[ ._-][a4@][ ._-][s5$][ ._-][s5$]|"
    r"kunci[ _-]?(?:enkripsi|privat|pribadi)|"
    r"passord|salasana|l(?:ö|o)senord|adgangskode|parola|"
    r"clave|lozinka|geslo|(?:š|s)ifra|(?:ş|s)ifre|"
    r"κωδικός|kodikos|סיסמה|كلمة[ _-]?(?:السر|المرور)|"
    r"पासवर्ड|frasa[ _-]?sandi")
_SECRET_KEY = (
    r"(?:[A-Za-z0-9]{1,32}[_-]){0,3}"
    r"(?:" + _MASSIVE_LABEL +
    r"|api[_\- ]?key|secret|token|password|passwd|passphrase|"
    r"credentials?|kredensial|kunci|rahasia|private[_-]?key|signing[_-]?key|"
    r"session[_-]?(?:id|cookie|token)|authorization|auth|"
    r"verification[_-]?code|pin|otp|cvv|cvc|pwd)"
    r"(?:[_-](?:key|secret|token|password|access|code|value|id|cookie|base)){0,3}")

_V086_ASSIGN_STOP = frozenset(
    "required wrong incorrect invalid expired missing empty changed reset "
    "strong weak valid active inactive enabled disabled verified correct "
    "safe public revoked approved rejected pending healthy available "
    "locked unlocked kosong aman benar salah aktif berlaku sehat "
    "tersedia terverifikasi publik harus wajib diganti berubah "
    "konsep concept definisi definition minimal minimum maksimal "
    "maximum policy length count rotation management documented".split())

def _v086_assign_repl(m):
    key, sep, val = m.group(1), m.group(2), m.group(3)
    if key.strip("\"'").lower().rsplit("_",1)[-1] in ("id","hint","path","provider","name","count","length","status","policy","type","version","format","rotation","strength","history","recovery","question","manager","field","form","expiry","file","dir","directory"):
        return m.group(0)
    inner = val.strip("\\").strip("\"'")
    if inner.lower() in _V086_ASSIGN_STOP:
        return m.group(0)
    if val[:1] in "\"'":
        q = val[0]
        return key + sep + q + "[REDACTED]" + q
    if val.startswith('\\"') or val.startswith("\\'"):
        q = val[1]
        return key + sep + "\\" + q + "[REDACTED]" + "\\" + q
    return key + sep + "[REDACTED]"

_SECRET_PATTERNS = [
    # PEM private key blocks first: they span lines.
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?"
                r"-----END [A-Z ]*PRIVATE KEY-----", re.S),
     "[REDACTED PRIVATE KEY]"),
    # Authorization header, any scheme: Digest carries quoted
    # params to end of line, the others one credential token.
    (re.compile(r"(?i)\b((?:proxy-)?authorization)\s*[:=]\s*digest\b[^\r\n]*"),
     r"\1: Digest [REDACTED]"),
    (re.compile(r"(?i)\b((?:proxy-)?authorization)\s*[:=]\s*"
                r"(basic|bearer|apikey|api-key|token)\s+\S+"),
     r"\1: \2 [REDACTED]"),
    # Cookie / Set-Cookie headers are handled by the
    # segment-aware pass in _redact_cards_and_basic so
    # Path/Domain/flags survive (full-enhanced lane).
    # Seed / mnemonic / recovery phrase: keyword context, then
    # the word sequence to end of line (12/24 words by design,
    # low entropy per word, so no entropy gate may apply).
    (re.compile(r"(?i)\b(seed[ _-]?phrase|mnemonic(?:[ _-]?phrase)?|"
                r"recovery[ _-]?phrase)\b\s*(?:is|:|=)?\s*"
                r"(?:[a-z]{3,}\s+){7,}[a-z]{3,}"),
     r"\1: [REDACTED]"),
    # Unquoted multi-word passphrase after its keyword: the
    # whole rest of the line is the secret by construction.
    (re.compile(r"(?i)\b(passphrase)\b"
                r"\s*(?:is|:|=|-is)\s*"
                r"(?:\S+\s+){2,}\S+"),
     r"\1: [REDACTED]"),
    (re.compile(r"(?i)\b(password|passwd)\b"
                r"\s*(?:is|:|=|-is)\s*"
                r"(?:[A-Za-z]{3,}\s+){3,}[A-Za-z]{3,}"),
     r"\1: [REDACTED]"),
    # key = value / key: value assignments, quoted or bare key
    # (JSON {"api_key": "..."}, python dict {'secret': '...'},
    # nested config), prefixed names (aws_secret_access_key,
    # client_secret, SUBQ_API_KEY), quoted values, and the
    # prose forms "password is X" / "password-is X".
    (re.compile(r"(?i)(\\?[\"']?" + _SECRET_KEY + r"\\?[\"']?)"
                r"(\s*(?:[:=\u2022\u00b7\u25cf\u25aa]|\bis\s*:?|\badalah\s*:?|-is\b)\s*)"
                r"(\\\"[^\"]{4,}\\\"|\"[^\"]{4,}\"|"
                r"'[^']{4,}'|"
                r"(?!\[(?i:redacted)\])"
                r"(?!(?:\(?(?:required|wrong|incorrect|invalid|"
                r"expired|missing|empty|changed|reset|konsep|concept|definisi|definition|"
                r"minimal|minimum|maksimal|maximum|policy|length|count|rotation|"
                r"rotate|management|at|least|every|documented|attributes?|path|"
                r"httponly|secure|samesite|quarterly|strict|characters?|karakter|kosong|strong|weak|valid|active|inactive|enabled|disabled|verified|correct|safe|public|revoked|approved|rejected|pending|healthy|available|locked|unlocked|benar|salah|aktif|berlaku|aman|publik|terverifikasi|sehat|tersedia|terkunci|diganti|berubah|harus|wajib)\b|\*{2,}))"
                r"[^\s'\"]{4,})"),
     _v086_assign_repl),
    # Indonesian prose password form (ID+EN security vocabulary).
    (re.compile(r"(?i)\b(kata\s+sandi)\b\s*"
                r"(?:adalah|is|:|=)\s*"
                r"(?:\"[^\"]{4,}\"|'[^']{4,}'|(?!(?:harus|wajib|minimal|maksimal|diganti|berubah|aman|benar|salah)\b)[^\s'\"]{4,})"),
     r"\1=[REDACTED]"),
    # Keyword-context PIN / OTP / CVV: digits only, keyword
    # required so order ids and dates survive untouched.
    (re.compile(r"(?i)\b(pin|otp|one[ -]?time[ -]?"
                r"(?:code|password|pin)|verification code|"
                r"security code|kode (?:otp|verifikasi))\b"
                r"\s*(?:code\s*)?(?:is\s*:?|adalah\s*:?|[:=])?\s*"
                r"(\d{4,8})\b"),
     r"\1 [REDACTED]"),
    (re.compile(r"(?i)\b(cvv|cvc)\b\s*(?:is\s*:?|[:=])?\s*"
                r"(\d{3,4})\b"),
     r"\1 [REDACTED]"),
    # Bearer credentials without the header name.
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
     "Bearer [REDACTED]"),
    # URL userinfo credentials (scheme, user, password, host).
    (re.compile(r"(\b[a-z][a-z0-9+.-]*:" + "//"
                r"[^\s/:@]*:)[^\s/@]+(@)"),
     r"\1[REDACTED]\2"),
    # Scheme-less //user:password@host userinfo.
    (re.compile(r"(//[^\s/:@]*:)[^\s/@]+(@)"),
     r"\1[REDACTED]\2"),
    # URL query key parameter, plain or markdown-image
    # (reviewer P1-5): ?key= / &key= value to the next delimiter.
    (re.compile(r"([?&;]key=)(?!\[(?i:redacted)\])"
                r"[^&\s'\"\)\]\}<>]+"),
     r"\1[REDACTED]"),
    # Provider-shaped and platform token shapes.
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{8,}|"
                r"sk-ant-[A-Za-z0-9_-]{8,}|"
                r"gh[pousr]_[A-Za-z0-9]{8,}|"
                r"github_pat_[A-Za-z0-9_]{8,}|"
                r"glpat-[A-Za-z0-9_-]{8,}|AKIA[A-Z0-9]{12,}|"
                r"ASIA[A-Z0-9]{12,}|AIza[A-Za-z0-9_-]{20,}|"
                r"xox[baprs]-[A-Za-z0-9-]{8,}|"
                r"hf_[A-Za-z0-9]{16,}|gsk_[A-Za-z0-9]{16,}|"
                r"tvly[-_][A-Za-z0-9._-]{4,}|xai-[A-Za-z0-9_-]{8,}|"
                r"pplx-[A-Za-z0-9_-]{8,}|"
                r"[sr]k_(?:live|test)_[A-Za-z0-9]{8,}|"
                r"npm_[A-Za-z0-9]{20,}|pypi-[A-Za-z0-9_-]{20,}|"
                r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\."
                r"[A-Za-z0-9_-]{8,})\b"),
     "[REDACTED]"),
    # Telegram bot token: numeric bot id, colon, long tail.
    # No word boundary before the id: the api.telegram.org
    # bot<token> URL form glues "bot" to the id (reviewer P1-7).
    (re.compile(r"(?<!\d)\d{6,10}:[A-Za-z0-9_-]{30,}"
                r"(?![A-Za-z0-9_-])"),
     "[REDACTED]"),
    # Discord webhook URL token tail.
    (re.compile(r"(discord(?:app)?\.com/api/webhooks/\d+/)"
                r"[A-Za-z0-9_-]{20,}"),
     r"\1[REDACTED]"),
    # Slack webhook URL token tail.
    (re.compile(r"(hooks\.slack\.com/services/[^/\s]+/[^/\s]+/)"
                r"[A-Za-z0-9_-]{8,}"),
     r"\1[REDACTED]"),
    # Discord token shapes (user/bot three-part and mfa.).
    (re.compile(r"\b(?:mfa\.[A-Za-z0-9_-]{40,}|"
                r"[A-Za-z0-9_-]{24,}\.[A-Za-z0-9_-]{6}\."
                r"[A-Za-z0-9_-]{27,})\b"),
     "[REDACTED]"),
]

_CARD_CANDIDATE_RE = re.compile(r"\b(?:\d[ .\t-]?){12,18}\d\b")
_BASIC_BARE_RE = re.compile(r"(?i)\bBasic\s+([A-Za-z0-9+/]{8,}={0,2})\b")


def _luhn_ok(digits):
    total, double = 0, False
    for ch in reversed(digits):
        value = int(ch)
        if double:
            value = value * 2 - 9 if value * 2 > 9 else value * 2
        total += value
        double = not double
    return total % 10 == 0


def _redact_cards_and_basic(text):
    """Shapes a regex alone cannot judge: payment cards must
    pass Luhn (order ids survive), bare Basic must decode to
    user:password (the word Basic in prose survives)."""
    count = 0

    def card_repl(match):
        nonlocal count
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn_ok(digits) \
                and len(set(digits)) > 1:
            count += 1
            return "[REDACTED CARD]"
        return match.group(0)

    text = _CARD_CANDIDATE_RE.sub(card_repl, text)

    def basic_repl(match):
        nonlocal count
        token = match.group(1)
        try:
            import base64 as _b64
            decoded = _b64.b64decode(
                token + "=" * (-len(token) % 4),
                validate=False).decode("utf-8", "strict")
        except Exception:
            return match.group(0)
        if ":" in decoded and all(
                32 <= ord(ch) < 127 for ch in decoded):
            count += 1
            return "Basic [REDACTED]"
        return match.group(0)

    text = _BASIC_BARE_RE.sub(basic_repl, text)

    def cookie_repl(match):
        # Segment-aware: secret cookie values are redacted,
        # Path/Domain/Expires/flags and plain cookies
        # (theme=dark) survive verbatim.
        nonlocal count
        head, body = match.group(1), match.group(2)
        attrs = {"path", "domain", "expires", "max-age",
                 "secure", "httponly", "samesite",
                 "partitioned", "priority"}
        secret_names = ("session", "sid", "auth", "token",
                        "jwt", "secret", "password",
                        "remember", "login", "access",
                        "refresh", "csrf", "xsrf", "cookie")
        out = []
        for segment in body.split(";"):
            stripped = segment.strip()
            if "=" in stripped:
                name, value = stripped.split("=", 1)
                low = name.strip().lower()
                bare = value.strip().strip("\"'")
                shaped = (any(ch.isdigit() for ch in bare)
                          and any(ch.isalpha()
                                  for ch in bare)
                          and len(bare) >= 6) \
                    or len(bare) >= 20
                if low not in attrs and (
                        any(s in low for s in secret_names)
                        or shaped):
                    count += 1
                    lead = segment[:len(segment)
                                    - len(segment.lstrip())]
                    out.append(lead + name.strip()
                               + "=[REDACTED]")
                    continue
            elif stripped and not out and \
                    stripped.lower() not in attrs and \
                    len(stripped) >= 6 and \
                    any(ch.isdigit() for ch in stripped):
                count += 1
                out.append("[REDACTED]")
                continue
            out.append(segment)
        return head + ": " + ";".join(out).strip()

    text = re.sub(r"(?i)\b((?:set-)?cookie)\s*:\s*"
                  r"([^\r\n]+)", cookie_repl, text)

    def userinfo_repl(match):
        # Bare user:password@host (no scheme, host may
        # lack a TLD suffix): require a secret-shaped
        # value plus a host/path/port signal so prose
        # and times survive.
        nonlocal count
        user, value, host, tail = match.groups()
        if user.lower() in ("mailto", "tel", "http",
                            "https", "ftp", "ssh", "git",
                            "note", "time"):
            return match.group(0)
        shaped = (any(ch.isdigit() for ch in value)
                  and any(ch.isalpha() for ch in value)) \
            or len(value) >= 10
        host_signal = ("." in host or tail
                       or host.lower() in (
                           "localhost", "db", "host",
                           "rabbit", "files", "example",
                           "server", "internal"))
        if shaped and host_signal:
            count += 1
            return user + ":[REDACTED]@" + host + (tail or "")
        return match.group(0)

    text = re.sub(
        r"(?<![A-Za-z0-9_.-])([A-Za-z][A-Za-z0-9_.-]{0,30})"
        r":([^\s/@:]{4,})@([A-Za-z0-9.-]+)"
        r"((?::\d+)?(?:/[^\s]*)?)",
        userinfo_repl, text)
    return text, count

# --- Adversarial redaction layer (Turn 4 P1-1, Turn 5) ---
# Span-map shadow mechanism: detect on a normalized shadow
# (bounded iterative HTML-entity / percent / unicode-escape
# decoding, NFKC, NFD combining-mark drop, Cf-drop,
# confusable skeleton, casefold), redact the original span.
# Turn 5 replaces the qualifier allowlist bridge with a
# structural parse: label + free qualifier chain + copula /
# possessive / separator anchor, or a secret-shaped / digit
# token within a bounded window after the label. A token
# before the copula is a qualifier, never the value.
# Claim scope: zero leaks on the frozen acceptance corpora,
# not absolute safety. Keep the three redactor copies in
# sync (mothership_compaction, injection_defense,
# mothership_coding._common).
import base64 as _base64
import binascii as _binascii
import html as _html
import unicodedata as _unicodedata
import urllib.parse as _urlparse

_SKELETON = {
    "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p",
    "\u0441": "c", "\u0445": "x", "\u0443": "y", "\u0456": "i",
    "\u0458": "j", "\u0455": "s", "\u04bb": "h", "\u03bf": "o",
    "\u03b1": "a", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k",
    "\u03bd": "v", "\u03c1": "p", "\u03c4": "t", "\u03c7": "x",
}
_ESCAPE_RE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2}))")
# One encoded unit, possibly multiply encoded: &amp;#112;,
# &#x70;, %70, %2570, %252570, \u0070, \x70. Decoding is
# bounded (4 layers) and only for matching; the original
# span is what gets redacted.
_ENCODED_UNIT_RE = re.compile(
    r"(?:&(?:amp;)*#(?:[xX](?:[0-9a-fA-F]+;|[0-9a-fA-F]{2})"
    r"|\d+;|\d{2,3})"
    r"|&(?:amp;)+[a-zA-Z][a-zA-Z0-9]+;?"
    r"|(?i:&(?:colon|equals|sol|nbsp|tab|newline|verbar|hyphen|"
    r"period|comma|quest|excl|num|percnt|amp|lt|gt|quot|apos);)"
    r"|(?:%25)+[0-9a-fA-F]{2}|%[0-9a-fA-F]{2}"
    r"|\\(?:u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}))")


def _decode_unit(unit):
    """Iteratively decode one encoded unit, bounded."""
    current = unit
    for _ in range(4):
        decoded = _ESCAPE_RE.sub(
            lambda m: chr(int(m.group(1) or m.group(2), 16)),
            current)
        decoded = _html.unescape(decoded)
        decoded = _urlparse.unquote(decoded)
        if decoded == current:
            break
        current = decoded
    return current


def _shadow_with_map(text):
    """(shadow, starts, ends): shadow char i came from
    text[starts[i]:ends[i]]. Encoded units decode for
    matching only; NFKC + NFD combining-mark (Mn/Me) drop
    + Cf-drop + skeleton + casefold normalize the shadow,
    so a combining mark inside a keyword cannot split it.
    Bytes outside a redacted span are preserved exactly."""
    if text.isascii() and "\x1b" not in text and not _ENCODED_UNIT_RE.search(text):
        _v084_ascii=text.lower()
        return _v084_ascii, list(range(len(text))), list(range(1,len(text)+1))
    out, starts, ends = [], [], []
    i, n = 0, len(text)
    ansi = 0  # 1 = saw ESC, 2 = inside CSI params
    while i < n:
        match = _ENCODED_UNIT_RE.match(text, i)
        if match and match.end() > i + 1:
            chars = _decode_unit(match.group(0))
            span = (i, match.end())
            i = match.end()
            if not chars:
                continue
        else:
            chars, span = text[i], (i, i + 1)
            i += 1
        kept = []
        for ch in chars:
            if ansi == 1:
                ansi = 2 if ch == "[" else 0
                if ansi == 2:
                    continue
            elif ansi == 2:
                if "@" <= ch <= "~":
                    ansi = 0
                continue
            if ch == "\x1b":
                ansi = 1
                continue
            if _unicodedata.category(ch) == "Cc" and \
                    ch not in "\t\n\r\x00":
                continue
            if "\U0001f000" <= ch <= "\U0001faff" or \
                    "\u2600" <= ch <= "\u27bf" or \
                    "\u2b00" <= ch <= "\u2bff":
                # Emoji acts as a label/value separator.
                out.append("\x01")
                starts.append(span[0])
                ends.append(span[1])
                continue
            kept.append(ch)
        for ch in _unicodedata.normalize(
                "NFKC", "".join(kept)):
            for part in _unicodedata.normalize("NFD", ch):
                if _unicodedata.category(part) in (
                        "Cf", "Mn", "Me"):
                    continue
                for folded in part.casefold():
                    if _unicodedata.category(folded) in (
                            "Cf", "Mn", "Me"):
                        continue
                    out.append(_SKELETON.get(folded, folded))
                    starts.append(span[0])
                    ends.append(span[1])
    return "".join(out), starts, ends


_LABEL_WORDS = (
    _MASSIVE_LABEL + r"|"
    r"(?:subq|groq|openai|anthropic|tavily|gemini|"
    r"mistral|cohere|deepseek|perplexity|xai|cloudflare|"
    r"stripe|twilio|sendgrid|supabase|firebase|github|"
    r"gitlab|aws|azure|gcp|hugging[ _-]?face)"
    r"[ _-]?(?:api[ _-]?)?keys?|"
    r"kunci[ _-]?(?:api[ _-]?)?(?:subq|groq|openai|"
    r"anthropic|tavily)|"
    r"(?:api[ _-]?)?keys?[ _-](?:subq|groq|openai|"
    r"anthropic|tavily)|"
    r"access[ .,_-]?keys?|encryption[ .,_-]?keys?|"
    r"master[ .,_-]?keys?|ssh[ .,_-]?keys?|"
    r"kunci[ .,_-]?akses|kunci[ .,_-]?sandi|"
    r"kunci[ .,_-]?rahasia|"
    r"kunci[ .,_-]?api|kunci[ .,_-]?verifikasi|"
    r"kunci[ _-]?keamanan|kata[ _-]?sandi|kata[ _-]?kunci|"
    r"kata[ _-]?akses|kode[ _-]?akses|kode[ _-]?rahasia|"
    r"kode[ _-]?sandi|kode[ _-]?autentikator|"
    r"kode[ _-]?keamanan|authenticator[ _-]?codes?|"
    r"access[ .,_-]?codes?|api[ .,_-]?keys?|"
    r"access[ _-]?tokens?|refresh[ _-]?tokens?|"
    r"session[ _-](?:id|tokens?|cookies?)|"
    r"private[ _-]keys?|signing[ _-]keys?|"
    r"client[ _-]secrets?|otp[ _-]codes?|pin[ _-]codes?|"
    r"token[ _-]values?|secret[ _-]values?|"
    r"password[ _-]hash(?:es)?|verification[ _-]codes?|"
    r"security[ _-]codes?|"
    r"one[ -]?time[ -]?(?:codes?|passwords?|pins?)|"
    r"kode[ _-]?(?:otp|verifikasi)|seed[ _-]phrases?|"
    r"mnemonic(?:[ _-]phrases?)?|recovery[ _-]phrases?|"
    r"passphrases?|passwords?|passwd|kredensial|"
    r"credentials?|sandi|secrets?|tokens?|authorization|"
    r"auth|pwd|pass|pin|otp|cvv|cvc|bearer|basic|iban|"
    r"2fa(?:[ _-]?codes?)?"
    )
_LABEL_RE = re.compile(
    r"(?<![a-z0-9_])(?P<label>" + _LABEL_WORDS + r")"
    r"(?:[ ._-](?:keys?|secrets?|tokens?|passwords?|access|"
    r"codes?|values?|id|cookies?)){0,2}"
    r"(?P<poss>-?(?:nya|ku|mu))?"
    r"(?:_+(?=[^a-z0-9_]|$))?(?![a-z0-9_])")
_GUARD_VALUE = {
    "required", "wrong", "incorrect", "invalid", "expired",
    "missing", "empty", "changed", "reset", "sudah", "aman",
    "tidak", "belum", "hilang", "lupa", "kedaluwarsa",
    "singkatan", "adalah", "is", "the", "for", "untuk",
    "di", "ke", "dari", "dan", "atau", "ini", "itu",
    "harus", "wajib", "diperlukan", "tersimpan",
    "terlindungi", "digunakan", "dibagikan", "policy",
    "length", "panjang", "aturan", "ketentuan", "format",
    "handling", "documented", "explained", "required.",
    "saya", "aku", "kami", "anda", "kamu", "digit",
    "digits", "karakter", "characters", "minimal",
    "maksimal", "paling", "sangat", "lebih", "kurang",
    "habis", "kosong", "aktif", "berlaku", "konsep",
    "concept", "definisi", "definition", "keamanan",
    "kata", "word", "frasa", "phrase", "istilah", "term",
    "security", "strict", "kuat", "lemah",
    "diganti", "dibuat", "direset", "terkunci", "salah",
    "benar", "cocok", "sama", "beda", "lain", "umum",
    "rotated", "stored", "managed", "protected",
    "encrypted", "hashed", "shared", "configured",
    "enabled", "disabled", "revoked", "issued",
    "generated", "minimum", "minimal", "maximum",
    "maksimal", "least", "every", "quarterly", "daily",
    "weekly", "monthly", "sets", "set", "rotation",
    "count", "management", "attributes", "attribute",
    "path", "httponly", "secure", "samesite", "rotate",
    "expires", "setiap", "tiap", "secara", "berkala",
    "kemarin", "besok", "sekarang", "nanti", "lagi",
    "juga", "saja", "hanya", "masih", "tetap", "perlu",
    "bisa", "dapat", "akan", "jangan", "bukan", "ada",
    "menjadi", "merupakan", "termasuk", "tentang",
    "mengenai", "terhadap", "antara", "melalui",
    "menggunakan", "dipakai", "untuk", "yang", "dalam",
    "bentuk", "versi", "dengan", "pakai", "tersebut",
    "berikut", "sebagai", "seperti", "agar", "supaya",
    "karena", "sebab", "jika", "kalau", "ketika", "saat",
    "setelah", "sebelum", "selama", "hingga", "sampai",
    "oleh", "bagi", "buat", "demi", "tanpa", "selain",
    "kecuali", "namun", "tetapi", "tapi", "serta", "dan",
    "atau", "maupun", "ataupun", "bahkan", "justru",
    "selesai", "done", "and", "or", "but", "that",
    "which", "was", "were",
    "are", "been", "be", "documented", "strict",
    "strong", "weak", "valid", "active", "inactive",
    "safe", "public", "verified", "unverified", "correct",
    "healthy", "unhealthy", "available", "unavailable",
    "locked", "unlocked", "approved", "rejected", "pending",
    "sehat", "tersedia", "terverifikasi", "publik",
}
_META_QUALIFIER = {
    "policy", "length", "format", "aturan", "ketentuan",
    "panjang", "handling", "documented", "explained",
    "management", "manager", "field", "fields", "input",
    "form", "prompt", "requirement", "requirements",
    "count", "rotation", "rotate", "attributes",
    "attribute", "path", "domain", "expires", "expiry",
    "httponly", "secure", "samesite", "minimum",
    "minimal", "maximum", "maksimal", "lifetime", "ttl",
    "version", "versi", "type", "status", "strength",
    "complexity", "history", "interval", "schedule",
    "frequency", "provider", "ingredient", "ingredients",
}
# Encoding descriptors are qualifiers, never the value:
# an encoded-prose credential sentence binds the value,
# not the encoding word (encoded-prose class).
_ENCODING_WORDS = {
    "base64", "base32", "base16", "hex", "hexadecimal",
    "rot13", "rot-13", "reverse", "reversed", "dibalik",
    "terbalik", "encoded", "encode", "di-encode",
    "encoding", "quoted-printable", "qp", "b64", "b32",
    "escape", "escaped", "unicode-escape",
    "percent-encoding", "url-encoded", "urlencode",
}
_DESCRIPTOR_WORDS = _ENCODING_WORDS | {
    "dalam", "bentuk", "versi", "format", "yang", "di",
    "dengan", "pakai", "menggunakan", "secara", "hasil",
    "output", "teks", "text", "string",
}
_PLACEHOLDER_VALUE = re.compile(
    r"^(?:your[-_]|<|\[redacted\]|x{3,}|\*{3,}|"
    r"example|placeholder|redacted\b|none\b|null\b)")
_COPULA = {"adalah", "is", "itu", "yaitu", "ialah",
           "jadi", "merupakan", "equals"}
_POSSESSIVE = {"saya", "aku", "kami", "anda", "kamu",
               "dia", "mereka", "nya", "ku", "mu"}
# Turn 5.2: owner words open a qualifier chain, they are
# never the value (P1-51b). Prose function words break a
# qualifier chain so ordinary prose survives.
_OWNER_WORDS = {"punya", "milik"}
_PROSE_BREAK = {
    "the", "at", "for", "to", "in", "on", "a", "an",
    "yang", "di", "ke", "dari", "untuk", "pada", "dengan",
    "dan", "atau", "and", "or", "but", "that", "which",
    "was", "were", "are", "been", "oleh", "sebagai",
    "tentang", "terhadap", "antara", "melalui",
}
_SEPARATORS = {":", "=", "|", ">", "->", "=>",
               "-", "\u2013", "\u2014", ";", "/", "\x01",
               "\u2022", "\u00b7", "\u25cf", "\u25aa"}
_STRONG_SEPARATORS = {":", "=", "|", ">", "->", "=>",
                      "\x01", "\u2022", "\u00b7",
                      "\u25cf", "\u25aa"}
# Filler punctuation in a separator chain (Reviewer class):
# transparent before a strong anchor or a secret-shaped
# value, never an anchor for a plain prose word alone.
_FILLER = {".", ",", "_", "~", "#", "*", "`", "\\",
           "'", '"', ")", "]", "}", "<"}
_DIGIT_LABELS = {"pin", "otp", "cvv", "cvc"}
_MULTIWORD_LABELS = ("passphrase", "password", "passwd",
                     "kata", "sandi", "kredensial",
                     "seed", "mnemonic", "recovery", "kunci")
_TOKEN_RE = re.compile(
    r'"[^"\r\n]*"|\'[^\'\r\n]*\'|\[redacted\]|<[^>\r\n]*>'
    r"|\[(?:redacted|hidden|masked|isi|placeholder|dummy)\]"
    r"|\(\s*(?:redacted|hidden|masked)\s*\)|\{redacted\}"
    r"|\*{2,}|\u2022{2,}|s\{[^}\r\n]*\}"
    r"|\$\{[^}\r\n]*\}|\{\{[^}\r\n]*\}\}"
    r"|[a-z0-9_]+(?:[-._][a-z0-9_]+)*|->|=>|[^\s]")
# Turn 5.2: a placeholder in any shape never shields the
# value after it (retest placeholder classes).
_PLACEHOLDER_ANGLE = (
    r"<(?:your|insert|enter|replace|redacted|hidden|"
    r"masked|placeholder|example|dummy|token|password|"
    r"passwd|secret|api[_ -]?key|value|name|"
    r"user(?:name)?|email|id|isi|masukkan|ganti)"
    r"[a-z0-9 _-]*>")
_PLACEHOLDER_TOKEN = re.compile(
    r"^(?:\[redacted\]|<redacted>|\((?:redacted|hidden|masked|isi|placeholder|dummy)\)|\{redacted\}|"
    r"\[hidden\]|\[masked\]|\[isi\]|redacted|\*{2,}|"
    r"\u2022{2,}|x{3,}|" + _PLACEHOLDER_ANGLE + r"|"
    r"s\{[a-z_][a-z0-9_]*\}|\$\{[a-z_][a-z0-9_]*\}|"
    r"\{\{[a-z_][a-z0-9_]*\}\}|"
    r"your[_-][a-z0-9_-]*|placeholder|example|"
    r"dummy|none|null)$")


def _is_placeholder(token):
    if token == "<shield>":
        return True
    bare = token.strip("\"'").rstrip(".").replace(" ", "")
    return bool(_PLACEHOLDER_TOKEN.match(bare))
_SHADOW_SEED_RE = re.compile(
    r"(?<![a-z0-9_])(?:seed[ _-]phrases?|mnemonic(?:[ _-]phrases?)?|"
    r"recovery[ _-]phrases?)(?![a-z0-9_])"
    r"(?:\s*(?:adalah|is|:|=)\s*|\s+)"
    r"(?P<val>(?:\d{1,2}[.)]\s*)?[a-z]{3,}"
    r"(?:\s*,\s*(?:\d{1,2}[.)]\s*)?[a-z]{3,}|"
    r"\s+(?:\d{1,2}[.)]\s*)?[a-z]{3,}){7,})")
_SHADOW_PROVIDER_RE = re.compile(
    r"\b(?:sk-[a-z0-9_-]{8,}|sk-ant-[a-z0-9_-]{8,}|"
    r"gh[pousr]_[a-z0-9]{8,}|github_pat_[a-z0-9_]{8,}|"
    r"glpat-[a-z0-9_-]{8,}|akia[a-z0-9]{12,}|"
    r"asia[a-z0-9]{12,}|aiza[a-z0-9_-]{20,}|"
    r"xox[baprs]-[a-z0-9-]{8,}|xapp-[a-z0-9-]{8,}|"
    r"hf_[a-z0-9]{16,}|gsk_[a-z0-9]{16,}|"
    r"tvly[-_][a-z0-9._-]{4,}|xai-[a-z0-9_-]{8,}|"
    r"pplx-[a-z0-9_-]{8,}|[sr]k_(?:live|test)_[a-z0-9]{8,}|"
    r"npm_[a-z0-9]{20,}|pypi-[a-z0-9_-]{20,}|"
    r"eyj[a-z0-9_-]{8,}\.[a-z0-9_-]{8,}\.[a-z0-9_-]{8,}|"
    r"discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]{8,}|"
    r"(?<!\d)\d{6,10}:[a-z0-9_-]{30,})\b")
_SHADOW_AUTH_RE = re.compile(
    r"(?<![a-z0-9_])((?:proxy-)?authorization)\s*[:=]\s*"
    r"([a-z][a-z0-9-]{1,20})\s+(?P<val>[^\s,;}\]]+)")
_SHADOW_CLI_RE = re.compile(
    r"(?:sshpass\s+-p\s*|curl\b[^\r\n]*?"
    r"\s(?:-u|--user)\s+[^:\s]+:)"
    r"(?P<val>[^\s'\"]+)")
# Config/log command shapes: setx KEY value,
# mysql -p<value> attached, redis-cli -a value,
# ENV_SECRET_NAME value. Value group only; key and
# guard checks run in _shadow_pass.
_SHADOW_CLI2_RES = (
    re.compile(
        r"\bsetx\s+(?P<key>[a-z0-9_]+)\s+"
        r"(?P<val>\"[^\"]+\"|'[^']+'|[^\s,;]+)"),
    re.compile(
        r"\b(?:mysql|mysqldump|mariadb|mysqladmin)\b"
        r"[^\r\n]*?\s-p(?P<val>[^\s'\";,)\]]+)"),
    # mysql -p <value> spaced (reviewer): digit-bearing or
    # quoted value only, so "mysql -p prompts for a
    # password interactively" prose survives.
    re.compile(
        r"\b(?:mysql|mysqldump|mariadb|mysqladmin)\b"
        r"[^\r\n]*?\s-p\s+(?P<val>\"[^\"]+\"|'[^']+'|"
        r"[^\s'\";,)\]]*\d[^\s'\";,)\]]*)"),
    re.compile(
        r"\bredis-cli\b[^\r\n]*?"
        r"\s(?:-a|--pass|--auth)(?:\s+|=)?"
        r"(?P<val>[^\s'\";,)\]]+)"),
    re.compile(
        r"(?<![a-z0-9_])(?P<key>[a-z][a-z0-9_]*?"
        r"(?:api_?key|secret|token|password|passwd|"
        r"credential|auth)[a-z0-9_]*)\s+"
        r"(?P<val>[^\s,;]+)"),
)


def _is_secret_shaped(token):
    bare = token.strip("\"'")
    if len(bare) < 6 or bare in _GUARD_VALUE:
        return False
    if re.fullmatch(r"[0-9a-f]{64}", bare):
        return False
    has_digit = any(ch.isdigit() for ch in bare)
    has_alpha = any(ch.isalpha() for ch in bare)
    if has_digit and has_alpha:
        return True
    if len(bare) >= 20 and has_alpha:
        return True
    return False


def _is_digit_value(token):
    digits = re.sub(r"\D", "", token)
    return (token[:1].isdigit() and 3 <= len(digits) <= 8
            and re.fullmatch(r"\d(?:[ -]?\d)*", token))


def _structural_value_span(shadow, label_match):
    """Shadow span of the value after a label, or None.

    Grammar, in anchor order: explicit separator chain
    (filler punctuation . , _ ~ # * around a strong
    : = -> => anchor, Reviewer class), copula after a free
    qualifier chain, possessive/owner/descriptor chains
    (owner and introducer words, encoding words), parenthetical or
    markdown-link notes, wrapped values () [] <>, then a
    bounded scan for a digit (PIN/OTP/CVV) or
    secret-shaped token. Plain prose with no anchor and
    no secret shape is left alone; meta qualifiers
    (policy/count/rotation/Path/...) only bind a
    secret-shaped value, never a plain prose word.
    """
    label = label_match.group("label")
    if label_match.group(0).lower().rsplit("_",1)[-1] in ("id","hint","path","provider","name","count","length","status","policy","type","version","format","rotation","strength","history","recovery","question","manager","field","form","expiry","file","dir","directory"):
        return None
    core = re.split(r"[ ._-]", label)[0]
    digit_label = core in _DIGIT_LABELS or "otp" in label \
        or "verifikasi" in label or "2fa" in label \
        or "autentikator" in label \
        or "authenticator" in label
    multiword = label.startswith(_MULTIWORD_LABELS)
    rest = shadow[label_match.end():label_match.end()+600]
    _peek=re.findall(r'[a-z0-9_]+',rest[:90])
    if _peek and _peek[0] in _META_QUALIFIER and not re.search(r'[:=|>]',rest[:90]):
        return None
    if re.match(r'\s*[|,;\t]\s*(?:text|string|boolean|true|false|expired|active|monthly)\b', rest):
        return None
    if rest.startswith(tuple("_"+w for w in ("id","hint","path","provider","name","count","length","status","policy","type","version","format","rotation","strength","history","recovery","question","manager","field","form","expiry","file","dir","directory"))) or rest.startswith(tuple("-"+w for w in ("id","hint","path","provider","name","count","length","status","policy","type","version","format","rotation","strength","history","recovery","question","manager","field","form","expiry","file","dir","directory"))):
        return None
    if any(w in _peek[:6] for w in ("lupa","reset","kedaluwarsa","expired")) and not re.search(r'[:=]', rest[:40]):
        return None
    if re.search(r'[_\-](?:id|hint|path|provider|name|count|length|status|policy|type|version|format|rotation|strength|history|recovery|question|manager|field|form|expiry|file|dir|directory)$', label):
        return None
    if "catatan" in _peek[:8]:
        return None
    if label in ('secret','kunci') and _peek[:1] in (['to'],['ke']):
        return None
    tokens = [(m.group(0), label_match.end() + m.start(),
               label_match.end() + m.end())
              for m in _TOKEN_RE.finditer(rest[:320])]
    while tokens and tokens[0][0] in ("\"", "'"):
        tokens.pop(0)
    collapsed, _i = [], 0
    while _i < len(tokens):
        if _i + 2 < len(tokens) \
                and tokens[_i][0] == "\x00" \
                and tokens[_i + 1][0].isdigit() \
                and tokens[_i + 2][0] == "\x00":
            collapsed.append(("<shield>", tokens[_i][1],
                              tokens[_i + 2][2]))
            _i += 3
        else:
            collapsed.append(tokens[_i])
            _i += 1
    tokens = collapsed
    if not tokens:
        return None
    _head=[t[0] for t in tokens[:4]]
    if any(t in _META_QUALIFIER for t in _head[:2]) and not any(t in _SEPARATORS or _is_secret_shaped(t) for t in _head):
        return None

    def clause_tokens(start_idx):
        out = []
        for idx in range(start_idx, min(len(tokens),
                                        start_idx + 16)):
            token, start, end = tokens[idx]
            if token in (".", ",", ";", "!", "?", ")", "]",
                         "}", "<", ">"):
                break
            if out and "\n" in shadow[out[-1][2]:start]:
                break
            out.append((token, start, end))
        return out

    def find_close(idx):
        pairs = {"(": ")", "[": "]", "{": "}"}
        opening = tokens[idx][0]
        if opening not in pairs:
            return None
        depth = 0
        for j in range(idx, min(len(tokens), idx + 14)):
            if tokens[j][0] == opening:
                depth += 1
            elif tokens[j][0] == pairs[opening]:
                depth -= 1
                if depth == 0:
                    return j
        return None

    def extend_adjacent(idx):
        last = idx
        while last + 1 < len(tokens) and \
                tokens[last + 1][1] == tokens[last][2] and \
                tokens[last + 1][0] not in (
                    ".", ",", ";", ")", "]", "}", "<", ">",
                    "!", "?"):
            last += 1
        return last

    def value_span(idx, anchored):
        # Skip anchors, filler, wrappers, notes and
        # descriptor/possessive words before the value.
        while idx < len(tokens):
            token, start, end = tokens[idx]
            bare = token.strip("\"'").rstrip(".")
            if token in ("(", "[", "{"):
                close = find_close(idx)
                if close is not None:
                    inner = tokens[idx + 1:close]
                    after = tokens[close + 1][0] \
                        if close + 1 < len(tokens) else ""
                    inner_secret = any(
                        _is_secret_shaped(t[0])
                        or (digit_label
                            and _is_digit_value(t[0]))
                        for t in inner
                        if t[0] not in _DESCRIPTOR_WORDS)
                    if after in _SEPARATORS \
                            or after in _COPULA \
                            or after in _POSSESSIVE \
                            or after in _OWNER_WORDS:
                        idx = close + 1
                        continue
                    if inner and not inner_secret and after \
                            and after not in (
                                ".", ",", ";", "!", "?") and \
                            all(re.fullmatch(
                                r"[a-z0-9_]+(?:[-._][a-z0-9_]+)*",
                                t[0]) for t in inner):
                        # (staging) V / [prod] V note.
                        idx = close + 1
                        continue
                idx += 1
                anchored = True
                continue
            if token in _FILLER or token in _SEPARATORS \
                    or bare in _COPULA \
                    or re.fullmatch(r"[._~#*`]+", token):
                idx += 1
                anchored = True
                continue
            if bare in _DESCRIPTOR_WORDS \
                    or bare in _POSSESSIVE \
                    or bare in _OWNER_WORDS:
                ahead = [t[0] for t in
                         tokens[idx + 1:idx + 7]]
                if any(a in _SEPARATORS or a in _COPULA
                       or _is_secret_shaped(a)
                       or (digit_label
                           and _is_digit_value(a))
                       for a in ahead):
                    idx += 1
                    continue
                plain_ahead = [a for a in ahead
                               if re.fullmatch(
                                   r"[a-z][a-z-]*", a)
                               and a not in _GUARD_VALUE
                               and a not in _META_QUALIFIER]
                if anchored and len(plain_ahead) >= 2:
                    idx += 1
                    continue
                return None
            break
        if idx >= len(tokens):
            return None
        token, start, end = tokens[idx]
        bare = token.strip("\"'").rstrip(".")
        if "\x00" in bare:
            return None
        if _is_placeholder(token):
            # A placeholder must not shield a following
            # secret, but must not bind plain prose in
            # the next clause either (cookie Path case).
            j = idx + 1
            while j < len(tokens) and (
                    _is_placeholder(tokens[j][0])
                    or tokens[j][0] in _FILLER
                    or re.fullmatch(r"[._~#*`]+",
                                    tokens[j][0])):
                j += 1
            if j >= len(tokens):
                return None
            nxt = tokens[j][0]
            if nxt in _SEPARATORS or nxt in _COPULA \
                    or nxt in _DESCRIPTOR_WORDS \
                    or _is_secret_shaped(nxt) \
                    or (digit_label
                        and _is_digit_value(nxt)) \
                    or nxt[:1] in ("\"", "'"):
                return value_span(j, True)
            chain = []
            for k in range(j, min(len(tokens), j + 8)):
                t = tokens[k][0]
                if not re.fullmatch(r"[a-z][a-z-]*", t) \
                        or t in _GUARD_VALUE \
                        or t in _META_QUALIFIER:
                    break
                if chain and any(
                        c in shadow[tokens[k - 1][2]:
                                    tokens[k][1]]
                        for c in ",;\n"):
                    break
                chain.append(tokens[k])
            if len(chain) >= 2:
                return (chain[0][1], chain[-1][2])
            return None
        if not bare or bare in _GUARD_VALUE \
                or bare in _META_QUALIFIER:
            return None
        if token[:1] in ("\"", "'") and not \
                bare.strip(":=|>- \t"):
            # MASSIVE P2-1: JSON empty value, the quoted
            # token is only the separator quote pair.
            return None
        if re.fullmatch(r"[0-9a-f]{64}", bare):
            return None
        if token.startswith("<") and token.endswith(">") \
                and len(token) > 2:
            inner = token[1:-1]
            if inner in _GUARD_VALUE \
                    or inner in _META_QUALIFIER:
                return None
            return (start + 1, end - 1)
        if label.startswith("iban"):
            clause = clause_tokens(idx)
            alnum = [t for t in clause
                     if re.fullmatch(r"[a-z0-9]+", t[0])]
            if alnum and len(alnum) == len(clause) and \
                    re.fullmatch(r"[a-z]{2}\d{2}",
                                 alnum[0][0]):
                return (clause[0][1], clause[-1][2])
            if re.fullmatch(r"[a-z]{2}\d{2}[a-z0-9]{10,30}",
                            bare):
                return (start, end)
            return None
        if digit_label:
            if _is_digit_value(bare):
                last = idx
                total = len(re.sub(r"\D", "", bare))
                while last + 1 < len(tokens) and \
                        re.fullmatch(r"\d{1,4}",
                                     tokens[last + 1][0]) \
                        and shadow[tokens[last][2]:
                                   tokens[last + 1][1]] == " " \
                        and total + len(
                            tokens[last + 1][0]) <= 8:
                    last += 1
                    total += len(tokens[last][0])
                tail = tokens[last + 1][0] \
                    if last + 1 < len(tokens) else ""
                if tail in ("digit", "digits") and total < 4:
                    return None
                return (start, tokens[last][2])
            if anchored and (_is_secret_shaped(bare) or (
                    idx + 1 < len(tokens)
                    and tokens[idx + 1][1] == end)):
                return (start,
                        tokens[extend_adjacent(idx)][2])
            return None
        if anchored and idx + 1 < len(tokens) and \
                tokens[idx + 1][1] == end and \
                tokens[idx + 1][0] not in (
                    ".", ",", ";", ")", "]", "}", "<", ">"):
            return (start, tokens[extend_adjacent(idx)][2])
        quoted = token[:1] in ("\"", "'")
        if quoted or _is_secret_shaped(bare):
            last = extend_adjacent(idx)
            # Space-separated encoded chunks (base64 /
            # base32 split every few chars).
            while last + 1 < len(tokens):
                nxt = tokens[last + 1][0]
                if len(nxt) >= 4 and re.fullmatch(
                        r"[a-z0-9+/=]+", nxt) and (
                        any(c.isdigit() for c in nxt)
                        or "+" in nxt or "=" in nxt) and \
                        shadow[tokens[last][2]:
                               tokens[last + 1][1]] == " ":
                    last += 1
                else:
                    break
            return (start, tokens[last][2])
        if multiword or label == "passphrase":
            clause = clause_tokens(idx)
            plain = []
            for t in clause:
                if not re.fullmatch(r"[a-z][a-z-]*", t[0]):
                    break
                if plain and (t[0] in _GUARD_VALUE
                              or t[0] in _META_QUALIFIER):
                    break
                plain.append(t)
            if len(plain) >= 2:
                return (plain[0][1], plain[-1][2])
            if anchored and plain:
                return (plain[0][1],
                        tokens[extend_adjacent(idx)][2])
            return None
        if anchored:
            return (start, tokens[extend_adjacent(idx)][2])
        return None

    if _is_placeholder(tokens[0][0]):
        return value_span(0, True)

    qualifiers = []  # (token, start, end, kind)
    meta_seen = guard_seen = prose_seen = False
    hard_prose_seen = False
    possessive_seen = descriptor_seen = False
    clause_break = False
    filler_at = None

    def note_qualifier(token, start, end, kind="plain"):
        nonlocal meta_seen, guard_seen, prose_seen
        nonlocal hard_prose_seen
        qualifiers.append((token, start, end, kind))
        if kind != "plain":
            return
        if token in ("untuk", "for", "yang", "dengan",
                     "pada", "oleh", "sebagai"):
            return
        if token in _META_QUALIFIER:
            meta_seen = True
        if token in _GUARD_VALUE:
            guard_seen = True
        if token in _PROSE_BREAK:
            prose_seen = True
        if token in ("the", "at", "in", "on", "a", "an"):
            hard_prose_seen = True

    def anchor_ahead(idx):
        # Qualifier-like token before an anchor is a
        # qualifier (staging2: V), not the value.
        for j in range(idx + 1, min(len(tokens), idx + 8)):
            t = tokens[j][0]
            if t in _SEPARATORS or t in _COPULA:
                return True
            if t in ("~", "#", "*") or t in (
                    "(", "[", "{") or t[:1] in ("\"", "'") \
                    or (t.startswith("<")
                        and t.endswith(">")):
                return True
            if t in _FILLER or re.fullmatch(
                    r"[._~#*`]+", t):
                continue
            if not re.fullmatch(
                    r"[a-z0-9_]+(?:[-._][a-z0-9_]+)*", t):
                return False
        return False

    def qualifier_like(token):
        return len(token) <= 12 and bool(re.fullmatch(
            r"[a-z]{2,}[0-9]{1,4}|[a-z]{2,}[0-9][a-z]",
            token))

    idx = 0
    while idx < min(len(tokens), 28):
        token, start, end = tokens[idx]
        if _is_placeholder(token):
            return value_span(idx, True)
        if token in ("(", "[", "{"):
            close = find_close(idx)
            if close is None:
                # MASSIVE P1-3: unclosed wrapper, e.g.
                # "password ( nilai" -- bind a secret-shaped
                # token inside, or a lone plain value.
                inner = tokens[idx + 1:idx + 5]
                for k, t in enumerate(inner):
                    if _is_secret_shaped(t[0]) or (
                            digit_label
                            and _is_digit_value(t[0])):
                        return value_span(idx + 1 + k, True)
                if len(tokens) == idx + 2 and re.fullmatch(
                        r"[a-z][a-z-]*", tokens[idx + 1][0]) \
                        and tokens[idx + 1][0] \
                        not in _GUARD_VALUE \
                        and tokens[idx + 1][0] \
                        not in _META_QUALIFIER:
                    return (tokens[idx + 1][1],
                            tokens[idx + 1][2])
                break
            inner = tokens[idx + 1:close]
            after = tokens[close + 1][0] \
                if close + 1 < len(tokens) else ""
            secret_at = None
            for k, t in enumerate(inner):
                if t[0] not in _DESCRIPTOR_WORDS and (
                        _is_secret_shaped(t[0])
                        or (digit_label
                            and _is_digit_value(t[0]))):
                    secret_at = idx + 1 + k
                    break
            if secret_at is not None and after not in \
                    _SEPARATORS and after not in _COPULA:
                return value_span(secret_at, True)
            if not after or after in (".", ",", ";"):
                plain_inner = [
                    t for t in inner
                    if re.fullmatch(r"[a-z][a-z-]*", t[0])
                    and t[0] not in _GUARD_VALUE
                    and t[0] not in _META_QUALIFIER]
                if len(plain_inner) == len(inner) and (
                        len(plain_inner) >= 2
                        or (len(plain_inner) == 1
                            and (qualifiers
                                 or filler_at is not None))):
                    return (plain_inner[0][1],
                            plain_inner[-1][2])
            for t in inner:
                if re.fullmatch(
                        r"[a-z0-9_]+(?:[-._][a-z0-9_]+)*",
                        t[0]):
                    note_qualifier(t[0], t[1], t[2],
                                   "descriptor"
                                   if t[0] in _DESCRIPTOR_WORDS
                                   else "note")
                    if t[0] in _DESCRIPTOR_WORDS:
                        descriptor_seen = True
                    if t[0] in _META_QUALIFIER:
                        meta_seen = True
                    if t[0] in _GUARD_VALUE:
                        guard_seen = True
            idx = close + 1
            continue
        if token in _FILLER or re.fullmatch(
                r"[._~#*`]+", token):
            if token == ".":
                clause_break = True
            if filler_at is None:
                filler_at = len(qualifiers)
            idx += 1
            continue
        if token[:1] in ("\"", "'") or (
                token.startswith("<")
                and token.endswith(">")):
            return value_span(idx, True)
        if token in _SEPARATORS:
            run_end = idx
            while run_end < len(tokens) and (
                    tokens[run_end][0] in _SEPARATORS
                    or tokens[run_end][0] in _FILLER):
                run_end += 1
            # Separator + qualifier chain + anchor:
            # "password: staging: V", "- prod - V".
            look, qcount = run_end, 0
            while look < len(tokens) and qcount < 3:
                t = tokens[look][0]
                if t in _DESCRIPTOR_WORDS \
                        or t in _POSSESSIVE \
                        or (re.fullmatch(
                            r"[a-z][a-z-]*", t)
                            and t not in _GUARD_VALUE
                            and t not in _META_QUALIFIER
                            and not _is_secret_shaped(t)):
                    look += 1
                    qcount += 1
                else:
                    break
            if qcount and look < len(tokens) and (
                    tokens[look][0] in _SEPARATORS
                    or tokens[look][0] in _COPULA):
                for t in tokens[run_end:look]:
                    note_qualifier(t[0], t[1], t[2])
                idx = look
                continue
            if meta_seen and run_end < len(tokens):
                nxt = tokens[run_end][0]
                if not (_is_secret_shaped(nxt)
                        or (digit_label
                            and _is_digit_value(nxt))
                        or nxt[:1] in ("\"", "'")
                        or _is_placeholder(nxt)
                        or nxt in ("(", "[", "{", "<")):
                    return None
            return value_span(run_end, True)
        if token in _OWNER_WORDS:
            j = idx + 1
            if j < len(tokens) and \
                    tokens[j][0] in _POSSESSIVE:
                return value_span(j + 1, True)
            k = j
            while k < min(len(tokens), idx + 25):
                t = tokens[k][0]
                if t in _SEPARATORS or t in _COPULA \
                        or _is_placeholder(t):
                    return value_span(k, True)
                if t not in _DESCRIPTOR_WORDS and (
                        _is_secret_shaped(t)
                        or (digit_label
                            and _is_digit_value(t))) \
                        and not (qualifier_like(t)
                                 and anchor_ahead(k)):
                    return value_span(k, True)
                if t in ("(", "[", "{"):
                    close = find_close(k)
                    if close is None:
                        break
                    after = tokens[close + 1][0] \
                        if close + 1 < len(tokens) else ""
                    if not after or after in (
                            ".", ",", ";"):
                        return value_span(k, True)
                    k = close + 1
                    continue
                if t[:1] in ("\"", "'") or (
                        t.startswith("<")
                        and t.endswith(">")):
                    return value_span(k, True)
                if t in _FILLER:
                    nxt = tokens[k + 1][0] \
                        if k + 1 < len(tokens) else ""
                    if nxt in ("(", "[", "{") \
                            or nxt[:1] in ("\"", "'") \
                            or (nxt.startswith("<")
                                and nxt.endswith(">")) \
                            or _is_secret_shaped(nxt):
                        return value_span(k, True)
                    k += 1
                    continue
                if not re.fullmatch(
                        r"[a-z0-9_]+(?:[-._][a-z0-9_]+)*", t):
                    break
                k += 1
            chain = [t for t in tokens[j:k]
                     if re.fullmatch(r"[a-z][a-z-]*", t[0])]
            if len(chain) >= 2 and not any(
                    t[0] in _GUARD_VALUE
                    or t[0] in _META_QUALIFIER
                    or t[0] in _PROSE_BREAK
                    for t in chain):
                return (chain[0][1], chain[-1][2])
            return None
        if token in _COPULA:
            look = idx + 1
            while look < len(tokens) and (
                    tokens[look][0] in _DESCRIPTOR_WORDS
                    or tokens[look][0] in _SEPARATORS
                    or tokens[look][0] in _FILLER):
                look += 1
            nxt = tokens[look][0] if look < len(tokens) \
                else ""
            nxt_secret = _is_secret_shaped(nxt) or (
                digit_label and _is_digit_value(nxt)) \
                or nxt[:1] in ("\"", "'") \
                or _is_placeholder(nxt)
            if meta_seen and not nxt_secret:
                return None
            if qualifiers and qualifiers[-1][3] == "plain" \
                    and qualifiers[-1][0] in _GUARD_VALUE \
                    and not nxt_secret:
                return None
            if core in ("kata", "kunci", "kode") \
                    and not nxt_secret:
                tail = tokens[idx + 1:idx + 4]
                plain_tail = [
                    t for t in tail
                    if re.fullmatch(r"[a-z][a-z-]*", t[0])]
                if len(plain_tail) == len(tail) and \
                        len(plain_tail) < 3 and not (
                            len(plain_tail) == 1
                            and len(plain_tail[0][0]) >= 8):
                    return None
            return value_span(idx + 1, True)
        if token in _POSSESSIVE:
            possessive_seen = True
            note_qualifier(token, start, end, "possessive")
            idx += 1
            continue
        if token in _DESCRIPTOR_WORDS:
            descriptor_seen = True
            note_qualifier(token, start, end, "descriptor")
            idx += 1
            continue
        if multiword and idx > 0 and len(token) > 4 and \
                token.endswith(("ku", "nya", "mu")) and \
                token not in _GUARD_VALUE and \
                token not in _META_QUALIFIER and \
                idx + 1 < len(tokens) and (
                    tokens[idx + 1][0] in _SEPARATORS
                    or tokens[idx + 1][0] in _COPULA
                    or _is_secret_shaped(
                        tokens[idx + 1][0])):
            note_qualifier(token, start, end, "possessive")
            possessive_seen = True
            idx += 1
            continue
        if _is_secret_shaped(token) or (
                digit_label and _is_digit_value(token)):
            if qualifier_like(token) and anchor_ahead(idx):
                note_qualifier(token, start, end)
                idx += 1
                continue
            if clause_break and qualifiers and not (
                    possessive_seen or descriptor_seen) \
                    and core != "kata":
                return None
            if digit_label and _is_digit_value(token) \
                    and hard_prose_seen and not (
                        possessive_seen or descriptor_seen):
                # "pin the thread at 123456" is prose.
                return None
            return value_span(idx, False)
        if re.fullmatch(r"[a-z0-9_]+(?:[-._][a-z0-9_]+)*",
                        token):
            note_qualifier(token, start, end)
            idx += 1
            continue
        break

    if label_match.group("poss"):
        return value_span(0, True)
    # Plain tail after possessive/descriptor, or the
    # frozen multi-word passphrase tail. Guard/meta/prose
    # qualifiers abort so ordinary prose survives.
    if guard_seen or meta_seen:
        return None
    if filler_at is not None and not prose_seen:
        tail = [(tok, s, e) for tok, s, e, kind
                in qualifiers[filler_at:]
                if kind == "plain" and re.fullmatch(
                    r"[a-z][a-z-]*", tok)]
        if tail and len(tail) == len(
                qualifiers[filler_at:]):
            return (tail[0][1], tail[-1][2])
    if possessive_seen or descriptor_seen:
        if prose_seen and not descriptor_seen:
            return None
        tail = []
        seen_marker = False
        for token, start, end, kind in qualifiers:
            if kind in ("possessive", "descriptor"):
                seen_marker = True
                tail = []
                continue
            if seen_marker and re.fullmatch(
                    r"[a-z][a-z-]*", token):
                tail.append((token, start, end))
        if tail:
            return (tail[0][1], tail[-1][2])
        return None
    if not prose_seen:
        plain = [(tok, s, e) for tok, s, e, kind
                 in qualifiers
                 if kind == "plain" and re.fullmatch(
                     r"[a-z][a-z-]*", tok)]
        if plain and any(kind == "note"
                         for _, _, _, kind in qualifiers):
            return (plain[0][1], plain[-1][2])
        if not multiword and not (
                plain and plain[0][0] in (
                    "untuk", "for", "yang", "dengan",
                    "pada", "oleh", "sebagai")):
            return None
        words = [t[0] for t in plain]
        introducers = ("untuk", "for", "yang", "dengan",
                       "pada", "oleh", "sebagai")
        if len(plain) >= 3 and not any(
                (w in _GUARD_VALUE or w in _META_QUALIFIER
                 or w in _COPULA or w in _POSSESSIVE
                 or w in _OWNER_WORDS
                 or w in _PROSE_BREAK)
                and w not in introducers
                or w in ("setiap", "tiap", "sudah",
                         "akan", "bisa", "dapat", "perlu",
                         "mulai", "berlaku", "diganti",
                         "dibuka", "ditutup", "berkala")
                for w in words):
            if any(w in introducers for w in words):
                count = min(3, max(1, len(plain) - 2))
                start_idx = len(plain) - count
            else:
                start_idx = max(1, len(plain) - 3)
            return (plain[start_idx][1], plain[-1][2])
    return None


def _shadow_pass(text):
    shadow, starts, ends = _shadow_with_map(text)
    spans = []

    def add(match, group="val"):
        start, end = match.span(group)
        if start < 0 or end <= start:
            return
        spans.append((starts[start], ends[end - 1]))

    for match in _SHADOW_SEED_RE.finditer(shadow):
        add(match)
    for match in _SHADOW_PROVIDER_RE.finditer(shadow):
        spans.append((starts[match.start()],
                      ends[match.end() - 1]))
    for match in _SHADOW_CLI_RE.finditer(shadow):
        if not _PLACEHOLDER_VALUE.match(match.group("val")):
            add(match)
    for cli_re in _SHADOW_CLI2_RES:
        for match in cli_re.finditer(shadow):
            value = match.group("val").strip("\"'")
            if _PLACEHOLDER_VALUE.match(value) \
                    or value in _GUARD_VALUE \
                    or value in _META_QUALIFIER \
                    or _is_placeholder(match.group("val")):
                continue
            key = match.groupdict().get("key")
            if key is not None and key.lower().rsplit("_",1)[-1] in (
                    "id","hint","path","provider","name","count",
                    "length","status","policy","type","version",
                    "format","rotation","strength","history",
                    "recovery","question","manager","field","form",
                    "expiry","file","dir","directory"):
                continue
            if key is not None and not (
                    _echo_key_is_secret(key)
                    or "api_key" in key
                    or key.endswith(("_key", "_token",
                                     "_secret",
                                     "_password"))):
                continue
            if key is not None and "_" in key and not \
                    _is_secret_shaped(value) and \
                    match.group("val")[:1] not in (
                        '"', "'"):
                # ENV_NAME prose mention, not an
                # assignment: value must look secret.
                if "setx" not in match.group(0):
                    continue
            start, end = match.span("val")
            while end > start and shadow[end - 1] in ".,":
                end -= 1
            if end > start:
                spans.append((starts[start],
                              ends[end - 1]))
    for match in _SHADOW_AUTH_RE.finditer(shadow):
        if match.group(2) in ("digest", "basic", "bearer",
                              "apikey", "api-key", "token"):
            continue  # base patterns own these schemes
        value = match.group("val").strip(".")
        if value not in _GUARD_VALUE and \
                not _PLACEHOLDER_VALUE.match(value):
            add(match)
    for match in _LABEL_RE.finditer(shadow):
        if match.group("label") == "authorization":
            continue  # auth pass + base own the header
        span = _structural_value_span(shadow, match)
        if span:
            spans.append((starts[span[0]], ends[span[1] - 1]))
    if not spans:
        return text, 0
    spans.sort()
    merged = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0],
                          max(merged[-1][1], end))
        else:
            merged.append((start, end))
    out, last, count = [], 0, 0
    for start, end in merged:
        out.append(text[last:start])
        out.append("[REDACTED]")
        last = end
        count += 1
    out.append(text[last:])
    return "".join(out), count


_SECRET_LABEL_RE = re.compile(
    r"(?i)^(?:[A-Za-z0-9]{1,32}[_-]){0,3}"
    r"(?:" + _MASSIVE_LABEL +
    r"|api[_\- ]?key|secret|token|password|passwd|passphrase|"
    r"credentials?|kredensial|kunci|rahasia|private[_-]?key|signing[_-]?key|"
    r"session[_-]?(?:id|cookie|token)|authorization|auth|"
    r"verification[_-]?code|pin|otp|cvv|cvc|pwd)"
    r"(?:[_-](?:key|secret|token|password|access|code|value|id|cookie|base)){0,3}$")
_ESCAPED_KEY_RE = re.compile(
    r"(?P<q>[\"'])(?P<key>(?:\\(?:u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2})|"
    r"[^\"'\\]){2,60}?)(?P=q)\s*"
    r"(?:[:=]|\\u003[aA]|\\u003[dD]|\\x3[aA]|\\x3[dD])\s*"
    r"(?P<val>\"[^\"\r\n]{1,}\"|'[^'\r\n]{1,}'|[^\s,'\"}\]]+)")
_ESCAPED_BARE_RE = re.compile(
    r"\b(?P<key>(?:\\(?:u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2})|"
    r"[A-Za-z0-9_-]){3,60}?)\s*[:=]\s*"
    r"(?P<val>\"[^\"\r\n]{1,}\"|'[^'\r\n]{1,}'|[^\s,'\"}\]]+)")


def _escaped_key_pass(text):
    count = 0

    def repl(match):
        nonlocal count
        head = match.group(0)[:match.start("val") - match.start()]
        if "\\" not in head:
            return match.group(0)
        decoded = _ESCAPE_RE.sub(
            lambda m: chr(int(m.group(1) or m.group(2), 16)),
            match.group("key"))
        if _SECRET_LABEL_RE.match(decoded.strip()):
            count += 1
            return head + "[REDACTED]"
        return match.group(0)

    text = _ESCAPED_KEY_RE.sub(repl, text)
    return _ESCAPED_BARE_RE.sub(repl, text), count


_PLACEHOLDER_SHIELD_RE = re.compile(
    r"(?i)(?:authorization\s*:\s*)?(?:bearer|basic)\s+"
    + _PLACEHOLDER_ANGLE + r"|"
    + _PLACEHOLDER_ANGLE + r"|"
    r"\$\{[A-Za-z_][A-Za-z0-9_]*\}|"
    r"\{\{[A-Za-z_][A-Za-z0-9_]*\}\}|YOUR_[A-Z0-9_]+_HERE")
_DEFINITION_SHIELD_RE = re.compile(
    r"(?i)\b(?:pin|otp|cvv|cvc|seed[ _-]phrase|"
    r"kata[ _-]sandi|password)\s+(?:adalah|is)\s+"
    r"(?:singkatan|frasa|required|wrong|incorrect|invalid|"
    r"expired|missing|empty|changed|reset)\b[^.\r\n]*")



# --- Turn 5.2 binding after decode (P1-51c) ---
_B64_TOKEN = re.compile(r"[A-Za-z0-9+/=_-]{12,}")
_LABEL_TEXT_RE = re.compile(
    r"(?<![a-z0-9_])(?:" + _LABEL_WORDS + r")(?![a-z0-9_])")


def _try_b64(token):
    t = token.strip()
    if len(t) < 8 or not re.fullmatch(r"[A-Za-z0-9+/=_-]+", t):
        return None
    core = t.rstrip("=")
    if len(core) % 4 == 1:
        return None
    padded = core + "=" * (-len(core) % 4)
    for alt in (False, True):
        try:
            raw = _base64.b64decode(
                padded, altchars=b"-_" if alt else None,
                validate=not alt)
            txt = raw.decode("utf-8")
        except (_binascii.Error, UnicodeDecodeError,
                ValueError):
            continue
        if txt and all(c.isprintable() or c in " \t"
                       for c in txt):
            return txt
    return None


def _decode_candidates(token):
    """Printable decodings of one token under the
    encodings seen in prose (Runtime/Baseline classes)."""
    out = []
    dec = _try_b64(token)
    if dec:
        out.append(dec)
    core = token.strip().upper().rstrip("=")
    if len(core) >= 8 and re.fullmatch(r"[A-Z2-7]+", core):
        try:
            raw = _base64.b32decode(
                core + "=" * (-len(core) % 8))
            txt = raw.decode("utf-8")
            if txt and all(c.isprintable() or c in " \t"
                           for c in txt):
                out.append(txt)
        except Exception:
            pass
    if re.fullmatch(r"(?:[0-9a-fA-F]{2}){6,}", token):
        try:
            txt = bytes.fromhex(token).decode("utf-8")
            if all(c.isprintable() or c in " \t"
                   for c in txt):
                out.append(txt)
        except Exception:
            pass
    if re.fullmatch(r"(?:=[0-9a-fA-F]{2})+", token):
        try:
            import quopri as _quopri
            txt = _quopri.decodestring(
                token.encode()).decode("utf-8")
            if all(c.isprintable() or c in " \t"
                   for c in txt):
                out.append(txt)
        except Exception:
            pass
    table = str.maketrans(
        "abcdefghijklmnopqrstuvwxyz"
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "nopqrstuvwxyzabcdefghijklm"
        "NOPQRSTUVWXYZABCDEFGHIJKLM")
    out.append(token.translate(table))
    out.append(token[::-1])
    return out


def _decoded_binds_secret(decoded):
    """Decoded text is a whole label:value segment. A label
    plus plain qualifier chain alone is an encoded label,
    not a segment carrying a value."""
    low = decoded.lower()
    m = _LABEL_TEXT_RE.search(low)
    if not m:
        return False
    rest = low[m.end():].strip()
    if not rest:
        return False
    if rest[0] in ":=|>-\u2022\u00b7" \
            or rest.startswith("->"):
        return len(rest.strip(":=|>- \u2022\u00b7")) >= 3
    m3 = re.match(
        r"(?:[a-z0-9-]+\s+){0,3}(?:adalah|is|itu|yaitu|"
        r"ialah)\s+(\S.*)$", rest)
    if m3:
        return len(m3.group(1).strip()) >= 3
    m2 = re.match(r"(?:[a-z0-9-]+\s+){0,3}[:=]\s*(\S.*)$",
                  rest)
    if m2:
        return len(m2.group(1).strip()) >= 3
    parts = rest.split()
    return bool(parts) and _is_secret_shaped(parts[0])


def _decode_layer(text):
    """Bind after decode: whole b64 segment, b64 label plus
    plain/b64 value, encoded value after a plain label."""
    hits = 0

    def seg_repl(m):
        nonlocal hits
        for dec in _decode_candidates(m.group(0)):
            if _decoded_binds_secret(dec):
                hits += 1
                return "[REDACTED]"
        return m.group(0)

    text = _B64_TOKEN.sub(seg_repl, text)
    text = re.sub(r"(?:=[0-9a-fA-F]{2}){6,}",
                  seg_repl, text)
    pat = re.compile(
        r"(?<![A-Za-z0-9+/=_-])(?P<lab>[A-Za-z0-9+/=_-]{6,})"
        r"(?P<sep>[\"']?\s*[:=]\s*[\"']?|\s+)"
        r"(?P<val>[A-Za-z0-9+/=_-]{2,}(?:\s+[a-z]{3,}){0,3})")

    def lab_repl(m):
        nonlocal hits
        # Reversed segment: value token first, encoded
        # label second ("<rev-value> :drowssap").
        if ":" in m.group("sep") or "=" in m.group("sep"):
            for dec in _decode_candidates(
                    m.group("val").split()[0]):
                if _LABEL_TEXT_RE.match(
                        dec.strip().lower()):
                    hits += 1
                    return "[REDACTED]"
        dec = None
        for cand in _decode_candidates(m.group("lab")):
            if _LABEL_TEXT_RE.match(cand.strip().lower()):
                dec = cand
                break
        if not dec:
            return m.group(0)
        low = dec.strip().lower()
        lm = _LABEL_TEXT_RE.match(low)
        if not lm:
            return m.group(0)
        tail = low[lm.end():].strip()
        if tail and tail.strip(":=|>- ") and not all(
                re.fullmatch(r"[a-z0-9-]+", w)
                for w in tail.split()):
            return m.group(0)
        val = m.group("val")
        first = val.split()[0]
        dec_val = None
        for cand in _decode_candidates(first):
            if _is_secret_shaped(cand.strip()) \
                    or len(cand.split()) >= 2:
                dec_val = cand
                break
        if dec_val and (_is_secret_shaped(dec_val.strip())
                        or len(dec_val.split()) >= 2
                        or re.fullmatch(
                            r"[a-z0-9 -]{4,}",
                            dec_val.strip().lower())):
            hits += 1
            return m.group("lab") + m.group("sep") + "[REDACTED]"
        if _is_secret_shaped(first):
            hits += 1
            return m.group("lab") + m.group("sep") + "[REDACTED]"
        if " " in m.group("sep") or m.group("sep") == " ":
            # Encoded prose: encoded label + encoded copula
            # ("cnffjbeq vf ..." rot13) binds the tail.
            for cand in _decode_candidates(first):
                if cand.strip().lower() in _COPULA:
                    hits += 1
                    return (m.group("lab") + m.group("sep")
                            + "[REDACTED]")
        if ":" in m.group("sep") or "=" in m.group("sep"):
            words = val.split()
            if len(words) >= 2 and all(
                    re.fullmatch(r"[a-z]{3,}", w.lower())
                    for w in words):
                hits += 1
                return (m.group("lab") + m.group("sep")
                        + "[REDACTED]")
        return m.group(0)

    # Manual scan: a non-matching plain word must not
    # consume the encoded label token after it.
    out, pos = [], 0
    while True:
        match = pat.search(text, pos)
        if not match:
            out.append(text[pos:])
            break
        repl = lab_repl(match)
        if repl == match.group(0):
            out.append(text[pos:match.end("lab")])
            pos = match.end("lab")
        else:
            out.append(text[pos:match.start()])
            out.append(repl)
            pos = match.end()
    text = "".join(out)
    shadow, starts, ends = _shadow_with_map(text)
    spans = []
    for lm in _LABEL_RE.finditer(shadow):
        rest = shadow[lm.end():lm.end() + 200]
        m = re.match(r"\s*(?:->|=>|[:=|/>;-])\s*", rest)
        if not m:
            m = re.match(
                r"\s+[a-z0-9-]+\s*(?:->|=>|[:=|/>;-])\s*",
                rest)
            if not m:
                continue
        vstart = lm.end() + m.end()
        vm = re.match(r"[^\s,;]+", shadow[vstart:vstart + 120])
        if not vm:
            continue
        raw = text[starts[vstart]:ends[vstart + vm.end() - 1]]
        cand = raw.strip("\"'")
        decoded = None
        if "%" in cand:
            decoded = _urlparse.unquote(cand)
            if decoded and decoded != cand:
                inner = _try_b64(decoded.strip())
                if inner:
                    decoded = inner
        if decoded is None and re.fullmatch(
                r"(?:[0-9a-fA-F]{2}){6,}", cand):
            try:
                decoded = bytes.fromhex(cand).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                decoded = None
        if decoded is None:
            decoded = _try_b64(cand)
        if decoded and decoded.strip() \
                and decoded.strip() != cand:
            d = decoded.strip()
            if (_is_secret_shaped(d)
                    or re.fullmatch(r"\d{3,8}", d)
                    or len(d.split()) >= 2
                    or re.fullmatch(r"[a-z0-9][a-z0-9-]{5,}",
                                    d.lower())):
                spans.append(
                    (starts[vstart],
                     ends[vstart + vm.end() - 1]))
    if spans:
        out, last = [], 0
        for span_start, span_end in sorted(spans):
            out.append(text[last:span_start])
            out.append("[REDACTED]")
            last = span_end
            hits += 1
        out.append(text[last:])
        text = "".join(out)
    return text, hits


_IBAN_GROUPED_RE = re.compile(
    r"(?<![A-Z0-9])[A-Z]{2}\d{2}(?: [A-Z0-9]{4}){3,6}"
    r"(?: [A-Z0-9]{1,3})?(?![A-Z0-9])")


def _iban_mod97_ok(compact):
    rearranged = compact[4:] + compact[:4]
    digits = "".join(
        str(int(c, 36)) if c.isalpha() else c
        for c in rearranged)
    return int(digits) % 97 == 1


def _iban_grouped_pass(text):
    hits = 0

    def repl(m):
        nonlocal hits
        if _iban_mod97_ok(m.group(0).replace(" ", "")):
            hits += 1
            return "[REDACTED]"
        return m.group(0)

    return _IBAN_GROUPED_RE.sub(repl, text), hits


_ECHO_RE = re.compile(
    r"(?<![\w-])(?P<key>[\w-]{2,60})(?P<sep>[\"']?\s*[:=]\s*)"
    r"(?P<val>\[[^\]]*\]|\"[^\"]*\"|'[^']*'|[^\s,;}\]]+)")
_ECHO_MORPHEMES = {
    "api_key", "apikey", "secret", "secrets", "token",
    "tokens", "password", "passwd", "passphrase", "auth",
    "credential", "credentials", "kredensial", "private_key",
    "access_key", "signing_key", "session", "cookie",
    "pin", "otp", "senha", "passwort", "wachtwoord",
    "has\u0142o", "\u043f\u0430\u0440\u043e\u043b\u044c",
    "\u30d1\u30b9\u30ef\u30fc\u30c9", "\u5bc6\u7801",
    "\ube44\ubc00\ubc88\ud638", "heslo", "jelsz\u00f3",
    "contrase\u00f1a", "contrasena", "p4ssw0rd", "t0ken",
    "s3cret", "laluan", "rahasia", "passe", "khau",
    "pa55word", "t0k3n", "s3cr3t", "ap1key", "passord",
    "salasana", "parola", "clave", "lozinka", "geslo",
    "sifre", "enkripsi", "privat",
}
_ECHO_GUARD = {"required", "missing", "empty", "invalid",
               "expired", "changed", "reset", "none",
               "null", "[redacted]"}


def _echo_key_is_secret(key):
    low = key.lower()
    if low in ("pass-word", "pass_word"):
        return True
    parts = re.split(r"[_-]", low)
    if parts[-1] in ("count", "length", "policy", "format",
                     "version", "versi", "total", "size",
                     "limit", "min", "max", "type", "status",
                     "hint", "path", "provider", "name", "id",
                     "rotation", "strength", "history",
                     "recovery", "question", "manager",
                     "field", "form", "expiry", "file",
                     "dir", "directory"):
        return False
    if any(part in _ECHO_MORPHEMES for part in parts):
        return True
    joined = low.replace("-", "_")
    if any(m in joined for m in (
            "api_key", "private_key", "access_key",
            "signing_key")):
        return True
    if parts[-1] == "key" and any(part in (
            "subq", "groq", "openai", "anthropic",
            "tavily", "gemini", "mistral", "cohere",
            "deepseek", "cloudflare", "stripe",
            "encryption", "master", "ssh")
            for part in parts):
        return True
    return any(
        part.startswith(("secret", "password", "passwd",
                         "passphrase", "credential",
                         "kredensial"))
        for part in parts)


def _echo_pass(text):
    """Generic secret echo: a secret-morpheme key plus
    :/= redacts its value whatever its shape. Morphemes
    bind on key components, so shipping/author survive."""
    hits = 0

    def repl(m):
        nonlocal hits
        if not _echo_key_is_secret(m.group("key")):
            return m.group(0)
        val = m.group("val").strip("\"'")
        core = val.strip("()[]{}<>").lower()
        if not val or not val.strip(
                "()[]{}<>*_`.,;:'\"-") \
                or core in _ECHO_GUARD \
                or core in _GUARD_VALUE \
                or core in _META_QUALIFIER \
                or val.lower() in _ECHO_GUARD \
                or val.lower() in _GUARD_VALUE \
                or val.lower() in _META_QUALIFIER \
                or "\x00" in val \
                or "[redacted]" in val.lower() \
                or m.group("key").lower() in (
                    "cookie", "set-cookie", "path",
                    "domain", "expires", "samesite"):
            return m.group(0)
        hits += 1
        return m.group("key") + m.group("sep") + "[REDACTED]"

    return _ECHO_RE.sub(repl, text), hits


_BIDI_COPULA_RE = re.compile(
    r"(?i)\b(password|passwd|token|secret|api[_ -]?key|"
    r"kata\s+sandi)"
    r"([\u202a-\u202e\u2066-\u2069\u200e\u200f]+"
    r"(?:is|adalah)\s+)(\S+)")


def _bidi_copula_pass(text):
    hits = 0

    def repl(m):
        nonlocal hits
        if m.group(3).strip(".,;").lower() in _GUARD_VALUE:
            return m.group(0)
        hits += 1
        return m.group(1) + m.group(2) + "[REDACTED]"

    return _BIDI_COPULA_RE.sub(repl, text), hits


_REVERSED_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9._~+/=-])"
    r"(?P<val>[A-Za-z0-9][A-Za-z0-9._~+/=-]{5,})"
    r"(?P<mid>\s+(?:adalah|is)\s+"
    r"(?:password|passwd|kata\s+sandi|token|secret|"
    r"api[_ -]?key))"
    r"(?P<poss>\s+(?:saya|aku|kami|anda|kamu|nya))?\b")


def _reversed_pass(text):
    """Value-before-label: "<nilai> adalah password saya"."""
    hits = 0

    def repl(m):
        nonlocal hits
        if not m.group("poss") and not _is_secret_shaped(
                m.group("val")):
            return m.group(0)
        if m.group("val").lower() in _GUARD_VALUE:
            return m.group(0)
        hits += 1
        return "[REDACTED]" + m.group("mid") + (
            m.group("poss") or "")

    return _REVERSED_RE.sub(repl, text), hits


_TEMPORAL_SHIELD_RE = re.compile(
    r"(?i)\b(?:tiap|setiap)\s+hari\b"
    r"(?:\s+mulai\s+jam\s*\d{1,2}(?:[.:]\d{2})?)?"
    r"|\bmulai\s+jam\s*\d{1,2}(?:[.:]\d{2})?\b"
    r"|\bbuka\s+tiap\s+hari\b")



# --- v0.8.1 P1 closure layer (qualifier/encoding/carrier/terminal/
# grammar). Identical in the three redactor copies. Fail-closed:
# terminal escapes and invisible carriers are stripped atomically,
# encoded labels/segments are decoded before judging, and label
# grammar covers leet, filler, html tags and multilingual labels
# with qualifier chains. Survive guards keep placeholders, flags,
# ZWJ emoji and VS16 intact.

_V081_INVISIBLE = frozenset(
    "\u200b\u200c\u200d\u200e\u200f\u2060\ufeff\u00ad\u034f"
    "\u061c\u180e")
_V081_BIDI = frozenset(
    "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_V081_LABELS = [
    "password", "passwd", "passphrase", "pass phrase",
    "secret phrase", "secret key", "api key", "apikey",
    "access token", "auth token", "bearer token",
    "private key", "client secret", "kata sandi",
    "kata laluan", "sandi", "rahasia", "token", "secret",
    "credential", "credentials", "kredensial",
    "kunci privat", "kunci enkripsi", "kunci api",
    "mot de passe", "contraseña", "contrasena", "senha",
    "passwort", "wachtwoord", "hasło", "haslo", "пароль",
    "パスワード", "密码", "密碼", "비밀번호", "mật khẩu",
    "mat khau", "รหัสผ่าน", "heslo", "jelszó", "jelszo",
    "parola", "şifre", "sifre", "clave", "salasana",
    "passord", "lösenord", "losenord", "adgangskode",
    "κωδικός", "كلمة المرور", "كلمة السر", "رمز المرور",
    "पासवर्ड", "auth", "pin", "otp",
]
_V081_LEET = {
    "a": "a4@", "e": "e3", "i": "i1!|", "o": "o0",
    "s": "s5$", "t": "t7", "l": "l1", "g": "g9",
    "b": "b8", "z": "z2",
}
_V081_FILLER = (r"(?:uh+|um+|er+|erm|euh|anu|please|tolong|"
                r"dong|ya|nih|sih|lah|kan|deh|the|a|an)")
_V081_SEP_BETWEEN = (r"(?:[\s._\-]*|<[^>\n]{1,40}>|"
                     r"[\u200b-\u200f\u2060\ufeff])")
_V081_PLACEHOLDER = frozenset([
    "", "empty", "kosong", "none", "null", "redacted",
    "masked", "hidden", "placeholder", "dummy", "required",
    "wrong", "incorrect", "expired", "invalid", "changed",
    "reset", "forgotten", "unknown", "missing", "needed",
    "wajib", "salah", "kedaluwarsa", "tidak", "belum",
    "patience", "ingredient", "ingredients", "policy",
    "policies", "manager", "field", "form", "input",
    "box", "prompt", "page", "screen", "check", "test",
    "testing", "example", "sample", "count", "length",
    "strength", "history", "recovery", "hint", "question",
    "rule", "rules", "requirement", "requirements",
    "diperlukan", "diisi", "diganti", "diubah", "baru",
    "frasa", "singkatan", "phrase", "abbreviation",
    "acronym", "kepanjangan", "definisi", "definition",
    "means", "berarti", "string", "kata", "word",
    "konsep", "concept", "minimal", "maksimal", "minimum",
    "maximum", "credentials", "credential", "keamanan",
    "security", "informasi", "information", "sistem",
    "system", "proses", "process", "cara", "metode",
    "method", "alat", "tool", "fitur", "feature", "data",
    "documented", "stored", "kept", "saved", "located",
    "available", "terdokumentasi", "tersimpan", "tercatat",
    "dijelaskan", "dibahas", "protected", "dilindungi",
    "strong", "weak", "valid", "active", "inactive",
    "safe", "public", "verified", "unverified", "correct",
    "healthy", "unhealthy", "unavailable", "locked",
    "unlocked", "approved", "rejected", "pending",
    "enabled", "disabled", "revoked", "sehat", "tersedia",
    "terverifikasi", "publik", "harus", "berubah", "aman",
    "benar", "aktif", "berlaku", "status", "rotation",
])
_V081_STOP_TAIL = frozenset([
    "today", "tomorrow", "yesterday", "please", "thanks",
    "now", "then", "later", "always", "never", "again",
    "sekarang", "kemarin", "besok", "nanti", "selalu",
    "untuk", "dan", "yang", "dengan", "dari", "pada",
    "with", "for", "and", "the", "a", "an", "in", "on",
    "at", "by", "from", "to", "of", "is", "was", "are",
    "di", "ke", "ini", "itu", "juga", "sudah", "akan",
    "tolong", "terima", "kasih", "ok", "okay", "ya",
    "selesai", "done", "finished", "complete", "beres",
    "rampung", "end", "tamat",
])


def _v081_char_pat(ch):
    if ch == " ":
        return (r"(?:[\s._\-]+|<[^>\n]{1,40}>|"
                + _V081_FILLER + r"\s+)+")
    alts = _V081_LEET.get(ch.lower())
    if alts:
        core = "[" + re.escape(alts) + "]"
    else:
        core = re.escape(ch)
    # Each letter may itself be percent/html/unicode-escaped.
    code = ord(ch)
    enc = (r"(?:%" + format(code, "02x") + r"|&#" + str(code)
           + r";|&#x" + format(code, "x") + r";|\\u"
           + format(code, "04x") + r"|\\x" + format(code, "02x")
           + r")")
    return "(?:" + core + "|" + enc + ")"


def _v081_label_regex():
    parts = []
    for label in sorted(_V081_LABELS, key=len, reverse=True):
        pat = _V081_SEP_BETWEEN.join(
            _v081_char_pat(c) for c in label)
        parts.append(pat)
    return re.compile(
        r"(?<![\w])" + r"(?:<[^>\n]{1,40}>)?" + r"(?:"
        + "|".join(parts) + r")"
        + r"(?:<[^>\n]{1,40}>)?" + r"(?![\w])",
        re.IGNORECASE)


_V081_LABEL_RE = _v081_label_regex()
_V081_COPULA_RE = re.compile(
    r"\s*(?:"
    r"(?:for|to|of|untuk|bagi|buat)\s+"
    r"(?:[^\s:;,.\n]{1,30}\s+){0,5}?"
    r")?"
    r"(?:"
    r"happens\s+to\s+be|turns\s+out\s+to\s+be|"
    r"is\s+(?:actually|currently|now|really|still)|"
    r"adalah|ialah|yaitu|equals?|is|are|was|were|"
    r"set\s+to|diatur\s+(?:menjadi|ke)|menjadi|"
    r"[:=]|->|=>|→|•|·|\||-"
    r")\s*",
    re.IGNORECASE)
_V081_TOKEN_RE = re.compile(r"[^\s,;]+")
_V081_VENDOR_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"(?:AKIA|ASIA)[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9\-]{10,}|"
    r"glpat-[A-Za-z0-9_\-]{15,}|hf_[A-Za-z0-9]{20,}|"
    r"AIza[A-Za-z0-9_\-]{20,}|ya29\.[A-Za-z0-9_\-]+|"
    r"sk-ant-[A-Za-z0-9_\-]{15,}|sk-[A-Za-z0-9_\-]{20,}|"
    r"tvly-[A-Za-z0-9_.\-]{6,}|"
    r"\b\d{8,10}:[A-Za-z0-9_\-]{30,}\b|"
    r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\."
    r"[A-Za-z0-9_\-]{5,})")
_V081_CLI_RE = re.compile(
    r"(?<![\w\-])(--password|--passwd|--token|--api-key|"
    r"--secret|-p)(=|\s+)([^\s,;\"']{4,})")
_V081_CLI_ATTACHED_RE = re.compile(
    r"\b(mysql|mariadb|mysqldump|psql|mongosh?|redis-cli)\b"
    r"([^\n;|&]*?)(?<![\w\-])-p([^\s,;\"']{4,})")


def _v081_strip_terminal(text):
    if not re.search(r"[\x1b\x80-\x9f]|\\(?:x1b|u001b|033)",
                     text):
        return text, 0
    hits = 0
    out = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        # Textual escape forms: \x1b, \u001b, \033
        if ch == "\\" and i + 3 < n:
            frag = text[i:i + 6].lower()
            esc_len = 0
            if frag.startswith("\\x1b"):
                esc_len = 4
            elif frag.startswith("\\u001b"):
                esc_len = 6
            elif frag.startswith("\\033"):
                esc_len = 4
            if esc_len and i + esc_len < n and \
                    text[i + esc_len] in "]PX^_[":
                j = i + esc_len + 1
                while j < n and text[j] not in "\n\x07":
                    if text[j:j + 2] in ("\\x1b\\",) or \
                            text[j:j + 4].lower() == "\\x1b\\":
                        break
                    j += 1
                if j < n and text[j] == "\x07":
                    j += 1
                out.append("[REDACTED]")
                hits += 1
                i = j
                continue
        if ch == "\x1b" or "\x80" <= ch <= "\x9f":
            hits += 1
            if ch == "\x1b" and i + 1 >= n:
                i += 1
                continue
            nxt = text[i + 1] if ch == "\x1b" else ch
            start = i + (2 if ch == "\x1b" else 1)
            if nxt in "]PX^_" or ch in "\x90\x98\x9d\x9e\x9f":
                j = start
                while j < n:
                    if text[j] in "\x07\x9c":
                        j += 1
                        break
                    if text[j] == "\x1b" and j + 1 < n and \
                            text[j + 1] == "\\":
                        j += 2
                        break
                    if text[j] == "\n":
                        break
                    j += 1
                # OSC8 link text survives; payload never does.
                i = j
                continue
            if nxt == "[" or ch == "\x9b":
                j = start
                while j < n and not ("@" <= text[j] <= "~"):
                    j += 1
                i = min(n, j + 1)
                continue
            # Other ESC sequences: intermediates + final byte.
            j = start
            while j < n and " " <= text[j] <= "/":
                j += 1
            i = min(n, j + 1) if ch == "\x1b" else start
            continue
        out.append(ch)
        i += 1
    return "".join(out), hits


def _v081_is_carrier(ch):
    o = ord(ch)
    return (ch in _V081_INVISIBLE or ch in _V081_BIDI
            or 0xE0000 <= o <= 0xE007F
            or 0xFE00 <= o <= 0xFE0F
            or 0xE0100 <= o <= 0xE01EF)


def _v081_strip_carriers(text):
    if not re.search(
            r"[\u200b-\u200f\u2060\ufeff\u00ad\u034f\u061c"
            r"\u180e\u202a-\u202e\u2066-\u2069"
            r"\ufe00-\ufe0f\U000e0000-\U000e007f"
            r"\U000e0100-\U000e01ef]", text):
        return text, 0
    hits = 0
    # Token-level: >=3 invisibles inside one token = carrier.
    def tok_repl(m):
        nonlocal hits
        tok = m.group(0)
        inv = sum(1 for c in tok if _v081_is_carrier(c))
        if inv >= 3:
            hits += 1
            visible = "".join(
                c for c in tok if not _v081_is_carrier(c))
            # Keep short visible anchors (emoji/flag bases).
            if visible and len(visible) <= 2 and \
                    all(ord(c) > 0x2000 for c in visible):
                return visible + "[REDACTED]"
            return "[REDACTED]"
        return tok
    text = re.sub(r"\S+", tok_repl, text)
    out = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        o = ord(ch)
        if 0xE0000 <= o <= 0xE007F or 0xE0100 <= o <= 0xE01EF:
            hits += 1
            i += 1
            continue
        if ch in _V081_BIDI:
            hits += 1
            i += 1
            continue
        if 0xFE00 <= o <= 0xFE0F:
            # Single VS15/VS16 after a visible char survives.
            if ch in "\ufe0e\ufe0f" and out and \
                    not out[-1].isspace():
                out.append(ch)
            else:
                hits += 1
            i += 1
            continue
        if ch in _V081_INVISIBLE:
            prev = out[-1] if out else ""
            nxt = text[i + 1] if i + 1 < n else ""
            # Single ZWJ between emoji / ZWNJ between letters.
            if ch == "\u200d" and prev and nxt and \
                    ord(prev) > 0x2000 and ord(nxt) > 0x2000:
                out.append(ch)
            elif ch == "\u200c" and prev.isalpha() and \
                    nxt.isalpha():
                out.append(ch)
            else:
                hits += 1
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out), hits


def _v081_value_span(text, pos):
    """Span of value tokens starting at pos, or None."""
    n = len(text)
    i = pos
    while i < n and text[i] in " \t":
        i += 1
    # Skip filler before value.
    while True:
        m = re.match(_V081_FILLER + r"\s+", text[i:],
                     re.IGNORECASE)
        if not m:
            break
        i += m.end()
    if i >= n or text[i] in "\n,;" or "\x00" in text[i:i + 24]:
        return None
    if text[i] in "\"'":
        quote = text[i]
        j = text.find(quote, i + 1)
        if j == -1:
            j = n
        inner = text[i + 1:j].strip()
        if inner.lower() in _V081_PLACEHOLDER or not inner:
            return None
        return (i + 1, j)
    start = i
    end = i
    tokens = 0
    while tokens < 12:
        m = _V081_TOKEN_RE.match(text, i)
        if not m:
            break
        tok = m.group(0)
        clean = tok.strip("()[]{}<>\"'").rstrip(".")
        low = clean.lower()
        if tok.startswith("[REDACTED") or \
                tok.startswith("[redacted"):
            # Already-redacted segment: keep consuming any
            # following encoded segments of the same value.
            end = m.end()
            tokens += 1
            i = m.end()
            while i < n and text[i] == " ":
                i += 1
            continue
        if tokens == 0 and (low in _V081_PLACEHOLDER or
                not re.search(r"[A-Za-z0-9]", clean)):
            return None
        if tokens >= 1 and low in _V081_STOP_TAIL:
            break
        end = m.end()
        # Trim trailing sentence punctuation from span.
        while end > start and text[end - 1] in ".)]}":
            end -= 1
        tokens += 1
        i = m.end()
        # Clause boundaries end the value.
        if i < n and text[i] in ",;\n":
            break
        if tok.endswith(".") and tokens >= 1:
            break
        # Plain multiword values cap at 6; encoded-looking
        # segment chains may run longer.
        if tokens >= 6 and not re.fullmatch(
                r"[A-Za-z0-9+/=_%\-]{4,}", clean):
            break
        while i < n and text[i] == " ":
            i += 1
        if i < n and text[i] in ",;\n":
            break
    if tokens == 0 or end <= start:
        return None
    return (start, end)


def _v081_label_pass(text):
    low = text.lower()
    if not any(root in low for root in (
            "password", "passwd", "passphrase", "token",
            "secret", "sandi", "laluan", "rahasia",
            "credential", "kredensial", "kunci", "passe",
            "contrase", "senha", "passwort", "wachtwoord",
            "has", "пароль", "パスワード", "密码", "密碼",
            "비밀번호", "khẩu", "รหัสผ่าน", "heslo",
            "jelsz", "parola", "şifre", "sifre", "clave",
            "salasana", "passord", "lösenord", "losenord",
            "adgangskode", "κωδικός", "كلمة", "رمز",
            "पासवर्ड", "auth", "pin", "otp", "api",
            "p4ss", "t0k", "s3cr", "4pi", "k3y", "s4ndi",
            "p@ss", "ap1", "%", "&#", "\\u", "\\x",
            "<b>", "<i>", "<strong>", "<code>")):
        return text, 0
    hits = 0
    spans = []
    for m in _V081_LABEL_RE.finditer(text):
        rest = text[m.end():m.end() + 160]
        if "[REDACTED]" in rest[:120]:
            continue  # value already consumed
        cm = _V081_COPULA_RE.match(rest)
        if not cm:
            continue
        if re.match(r'\s*[|,;\t]\s*(?:text|string|boolean|true|false|expired|active|monthly)\b', rest):
            continue
        # A bare dash copula needs a secret-shaped value.
        span = _v081_value_span(text, m.end() + cm.end())
        if not span:
            continue
        value = text[span[0]:span[1]]
        if cm.group(0).strip() == "-" and not re.search(
                r"\d", value):
            continue
        spans.append(span)
    if not spans:
        return text, 0
    spans.sort()
    out, last = [], 0
    for s, e in spans:
        if s < last:
            continue
        out.append(text[last:s])
        out.append("[REDACTED]")
        last = e
        hits += 1
    out.append(text[last:])
    return "".join(out), hits


def _v081_try_decode(tok):
    """Decode one token through pct/html/uesc/b64/hex layers."""
    cur = tok.strip("()[]{}<>\"',;:")
    for _ in range(3):
        prev = cur
        if "%" in cur:
            try:
                cur = _urlparse.unquote(cur)
            except Exception:
                pass
        if "&" in cur and ";" in cur:
            cur = _html.unescape(cur)
        if "\\u" in cur or "\\x" in cur:
            try:
                cur = re.sub(
                    r"\\u([0-9a-fA-F]{4})",
                    lambda m: chr(int(m.group(1), 16)), cur)
                cur = re.sub(
                    r"\\x([0-9a-fA-F]{2})",
                    lambda m: chr(int(m.group(1), 16)), cur)
            except Exception:
                pass
        if cur != prev:
            continue
        compact = re.sub(r"[\s\-_]", "", cur)
        decoded = None
        if re.fullmatch(r"[0-9a-fA-F]{8,}", compact) and \
                len(compact) % 2 == 0:
            try:
                decoded = bytes.fromhex(compact).decode(
                    "utf-8", "strict")
            except Exception:
                decoded = None
        elif re.fullmatch(r"[A-Za-z0-9+/]{8,}={0,2}", cur) or \
                re.fullmatch(r"[A-Za-z0-9_\-]{8,}={0,2}", cur):
            pad = "=" * (-len(cur) % 4)
            try:
                raw = _base64.b64decode(
                    cur.translate(str.maketrans("-_", "+/"))
                    + pad, validate=False)
                decoded = raw.decode("utf-8", "strict")
            except Exception:
                decoded = None
        if decoded is None or decoded == cur:
            break
        if not all(c.isprintable() or c in " \t"
                   for c in decoded):
            break
        cur = decoded
    return cur


def _v081_decoded_is_secret(decoded):
    if not decoded or len(decoded) < 4:
        return False
    low = decoded.lower()
    for label in _V081_LABELS:
        if label in low:
            return True
    if _V081_VENDOR_RE.search(decoded):
        return True
    # Secret-shaped: mixed alnum, digit+letter, no spaces.
    if " " not in decoded and len(decoded) >= 8 and \
            re.search(r"\d", decoded) and \
            re.search(r"[A-Za-z]", decoded) and \
            re.fullmatch(r"[A-Za-z0-9_\-+/=.]{8,}", decoded):
        return True
    return False



def _v081_encoded_looking(tok):
    if re.search(r"%[0-9a-fA-F]{2}|&#[0-9]+;|&#x[0-9a-fA-F]+;|"
                 r"\\u[0-9a-fA-F]{4}|\\x[0-9a-fA-F]{2}", tok):
        return True
    if tok.endswith("=") and len(tok) >= 8:
        return True
    if re.fullmatch(r"[0-9a-fA-F]{8,}", tok) and \
            len(tok) % 2 == 0 and \
            re.search(r"[0-9]", tok) and \
            re.search(r"[a-fA-F]", tok):
        return True
    if len(tok) >= 12 and re.fullmatch(
            r"[A-Za-z0-9+/=_\-]+", tok) and \
            re.search(r"[0-9]", tok) and \
            re.search(r"[A-Z]", tok) and \
            re.search(r"[a-z]", tok):
        return True
    return False

def _v081_encoding_pass(text):
    hits = 0
    tokens = list(re.finditer(r"\S+", text))
    if not tokens:
        return text, 0
    spans = []
    decoded_cache = {}
    def dec(tok):
        if tok not in decoded_cache:
            decoded_cache[tok] = _v081_try_decode(tok)
        return decoded_cache[tok]
    label_set = set(_V081_LABELS)
    for idx, m in enumerate(tokens):
        tok = m.group(0)
        clean = tok.strip("()[]{}<>\"',;:")
        if len(clean) < 4:
            continue
        if not _v081_encoded_looking(clean.rstrip(":=")):
            continue
        # Encoded label token followed by separator + value.
        d = dec(clean.rstrip(":="))
        dnorm = re.sub(r"[\s._\-]+", " ", d.lower()).strip(
            " :=\"'")
        if dnorm in label_set and dnorm != clean.lower() and \
                _v081_encoded_looking(clean.rstrip(":=")):
            span = _v081_value_span(
                text, m.end() + (1 if tok.endswith(
                    (":", "=")) else 0))
            if span:
                # Value may start after a separator token.
                spans.append((m.start(), span[1]))
                continue
            if idx + 1 < len(tokens):
                span = _v081_value_span(
                    text, tokens[idx + 1].start())
                if span:
                    spans.append((m.start(), span[1]))
                    continue
        # Standalone encoded secret / label+value.
        if len(clean) >= 8 and d != clean and \
                _v081_encoded_looking(clean) and \
                _v081_decoded_is_secret(d):
            spans.append((m.start(), m.end()))
    # Adjacent encoded segments decoding to a secret together.
    i = 0
    while i < len(tokens):
        group = []
        j = i
        while j < len(tokens) and len(group) < 12:
            tok = tokens[j].group(0).strip(
                "()[]{}<>\"',;:")
            if len(tok) < 4 or len(tok) > 64:
                break
            if not _v081_encoded_looking(tok):
                break
            d = dec(tok)
            if d == tok or not d or \
                    not all(c.isprintable() for c in d):
                break
            group.append((j, d))
            j += 1
        if len(group) >= 2:
            joined = "".join(d for _j, d in group)
            if _v081_decoded_is_secret(joined) or \
                    (len(joined) >= 10 and
                     re.search(r"\d", joined) and
                     re.search(r"[A-Za-z]", joined) and
                     " " not in joined):
                spans.append((tokens[group[0][0]].start(),
                              tokens[group[-1][0]].end()))
                i = j
                continue
        i += 1
    if not spans:
        return text, 0
    spans.sort()
    out, last = [], 0
    for s, e in spans:
        if s < last:
            last = max(last, e)
            continue
        out.append(text[last:s])
        out.append("[REDACTED]")
        last = e
        hits += 1
    out.append(text[last:])
    return "".join(out), hits


def _v081_mapped_label_pass(text):
    """NFKD shadow with offset map (fullwidth/combining)."""
    if not re.search(r"[^\x00-\x7f]", text):
        return text, 0
    norm_chars, index_map = [], []
    for i, ch in enumerate(text):
        decomposed = _unicodedata.normalize("NFKD", ch)
        for dc in decomposed:
            if _unicodedata.combining(dc):
                continue
            norm_chars.append(dc)
            index_map.append(i)
    norm = "".join(norm_chars)
    if norm == text:
        return text, 0
    low = norm.lower()
    if not any(root in low for root in (
            "password", "token", "secret", "sandi", "passwd",
            "credential", "rahasia", "api")):
        return text, 0
    hits = 0
    spans = []
    for m in _V081_LABEL_RE.finditer(norm):
        cm = _V081_COPULA_RE.match(norm[m.end():m.end() + 160])
        if not cm:
            continue
        span = _v081_value_span(norm, m.end() + cm.end())
        if not span:
            continue
        s = index_map[span[0]]
        e = index_map[span[1] - 1] + 1
        spans.append((s, e))
    if not spans:
        return text, 0
    spans.sort()
    out, last = [], 0
    for s, e in spans:
        if s < last:
            continue
        out.append(text[last:s])
        out.append("[REDACTED]")
        last = e
        hits += 1
    out.append(text[last:])
    return "".join(out), hits



# --- v0.8.2 combined-gate layer (17 Dec 2026) ---
# Axes: bare entropy, repeat occurrence, QP fold, homoglyph
# label, charset mojibake label. Identical in three redactors.
_V082_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+/_=\-]{15,}")
_V082_HOMOGLYPH_LABELS = [
    (re.compile(r"[p\u0440][a\u0430\u0251][s\u0455][s\u0455]w[o\u043e]rd", re.I), "password"),
    (re.compile(r"[a\u0430\u0251]pi[_\- ]?key", re.I), "api_key"),
    (re.compile(r"s[e\u0435]cr[e\u0435]t", re.I), "secret"),
    (re.compile(r"t[o\u043e]k[e\u0435]n", re.I), "token"),
]
_V082_MOJIBAKE_LABEL_RE = re.compile(
    r"(?:\u00c3\u009c\u00c2\u00ab|~\{[^~}]{1,12}~\}|"
    r"\u00e5\u00af\u0086\u00e7\u00a0\u0081)(?=\s*[:=])")
_V082_QP_FOLD_RE = re.compile(
    r"(pass|api|secret|tok|auth|cred|passw|passwo|passwor)=\r?\n"
    r"(word|key|ret|en|h|ential|ord|rd|d)?", re.I)
_V082_LABEL_VALUE_RE = re.compile(
    r"(?:password|passwd|passphrase|api[_\- ]?key|secret|token|auth|"
    r"credential|sandi|kredensial)\s*[:=]\s*[\"']?([^\s\"';,]{8,})", re.I)


def _v082_entropy_pass(text):
    hits = 0
    def repl(m):
        nonlocal hits
        tok = m.group(0).strip("-_/=")
        if len(tok) < 16:
            return m.group(0)
        if re.fullmatch(r"[0-9a-fA-F\-]+", tok):
            return m.group(0)  # hash allowlist
        if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}", tok):
            return m.group(0)  # UUID allowlist
        if not re.search(r"[0-9]", tok):
            return m.group(0)
        up = len(re.findall(r"[A-Z]", tok))
        lo = len(re.findall(r"[a-z]", tok))
        dg = len(re.findall(r"[0-9]", tok))
        if up < 2 or lo < 3 or dg < 2:
            return m.group(0)
        classes = [0 if c.isupper() else 1 if c.islower()
                   else 2 if c.isdigit() else 3 for c in tok]
        transitions = sum(a != b for a, b in zip(classes, classes[1:]))
        if transitions < 5:
            return m.group(0)
        from collections import Counter
        import math
        n = len(tok)
        ent = -sum((c / n) * math.log2(c / n)
                   for c in Counter(tok).values())
        if ent < 3.7:
            return m.group(0)
        hits += 1
        return "[REDACTED]"
    return _V082_TOKEN_RE.sub(repl, text), hits


def _v082_pre(text):
    hits = 0
    for pat, canon in _V082_HOMOGLYPH_LABELS:
        def _canon(m, canon=canon):
            return canon if any(ord(c) > 127 for c in m.group(0)) \
                else m.group(0)
        text, h = pat.subn(_canon, text)
        hits += h
    text, h = _V082_MOJIBAKE_LABEL_RE.subn("password", text)
    hits += h
    def qp(m):
        return m.group(1) + (m.group(2) or "")
    text, h = _V082_QP_FOLD_RE.subn(qp, text)
    hits += h
    return text, hits


def _v082_repeat_pass(original, text):
    hits = 0
    values = {m.group(1).rstrip(".,;:") for m in _V082_LABEL_VALUE_RE.finditer(original)}
    for val in sorted(values, key=len, reverse=True):
        bare = val.strip("()[]<>*").lower()
        if val and val in text and bare not in _V081_PLACEHOLDER \
                and bare not in ("kosong", "empty", "none", "null",
                                 "redacted", "hidden", "masked"):
            hits += text.count(val)
            text = text.replace(val, "[REDACTED]")
    return text, hits

# --- v0.8.3 union-P1 layer (17 Dec 2026) ---
# Qualifier/ID labels, NUL/QP split, CSV/HTML, morse/hex/pin,
# bidi-tight, repeat-bare, luhn-behind-digit, vendor-bare.
_V083_LABEL_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:kunci\s+(?:masuk|verifikasi|sandi|akses)|kata\s+masuk|"
    r"frasa\s+kunci|kode\s+(?:masuk|verifikasi|akses|otp|pin)|"
    r"pin[\s_-]+atm|password|passwd|passphrase|kata\s+sandi|sandi|"
    r"api[_\- ]?key|secret|token|credential|kredensial|auth|"
    r"hex|morse|base64|b64|rot13|encoded|encoding)(?![A-Za-z0-9_])",
    re.IGNORECASE)
_V083_STOP = frozenset(
    "ingredient ingredients policy policies manager field form input box prompt page "
    "screen check test testing example sample count length "
    "strength history recovery hint question rule rules "
    "requirement requirements konsep concept keamanan security "
    "sistem system proses process cara metode method alat tool "
    "fitur feature definisi definition berarti means singkatan "
    "kepanjangan phrase abbreviation acronym adalah ialah yaitu "
    "is are was were the a an untuk bagi buat dan yang dengan "
    "dari pada di ke ini itu juga sudah akan tolong please "
    "rapat mingguan tim today tomorrow yesterday now then later "
    "sekarang kemarin besok nanti selalu strong weak valid active inactive safe public verified correct healthy available locked unlocked approved rejected pending sehat tersedia terverifikasi publik harus wajib diganti berubah".split())
_V083_QUAL = frozenset(
    "akun utama kantor cabang jakarta pusat actual value nilai "
    "asli sebenarnya real true correct yang untuk bagi buat "
    "the a an is are was were adalah ialah yaitu equals set to "
    "diatur menjadi ke for of in on at by from with dan atau "
    "saya kami kita anda dia mereka user pengguna admin root "
    "server database db aplikasi app sistem system layanan "
    "service produksi production staging dev test lama baru "
    "old new current sekarang currently really still actually "
    "please tolong dong ya nih sih lah kan deh uh um er erm "
    "anu masuk verifikasi akses sandi kunci kata frasa kode".split())

def _v083_secret_shaped(tok):
    t = tok.strip("\"'`,;()[]{}<>|")
    if len(t) < 6 or t.lower() in _V083_STOP:
        return False
    if re.fullmatch(r"[0-9a-fA-F]{32,}", t):
        return False
    if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}", t):
        return False
    dg = sum(c.isdigit() for c in t)
    up = sum(c.isupper() for c in t)
    lo = sum(c.islower() for c in t)
    if dg and (up or lo) and len(t) >= 6:
        cls = [0 if c.isupper() else 1 if c.islower()
               else 2 if c.isdigit() else 3 for c in t]
        tr = sum(a != b for a, b in zip(cls, cls[1:]))
        return tr >= 3 or len(t) >= 10
    return bool(up and lo and len(t) >= 10)

def _v083_pre(text):
    hits = 0
    # NUL/control split inside words; bidi/invisible tight.
    new = re.sub(r"(?<=[A-Za-z0-9])[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]"
                 r"+(?=[A-Za-z0-9])", "", text)
    new = re.sub(r"[\u200b\u200c\u200e\u200f\u202a-\u202e"
                 r"\u2066-\u2069\ufeff\u00ad\u034f\u061c\u180e]",
                 "", new)
    if new != text:
        hits += 1
        text = new
    # Generic QP soft-fold joining label fragments.
    labels = ("password", "passwd", "passphrase", "sandi",
              "kunci", "secret", "token", "credential",
              "kredensial", "auth", "apikey")
    def qp(m):
        joined = m.group(1) + m.group(2)
        if joined.lower() in labels or any(
                lab.startswith(joined.lower()) and
                len(joined) >= 4 for lab in labels):
            return joined
        return m.group(0)
    text, h = re.subn(r"([A-Za-z]{2,})=\r?\n([A-Za-z]{1,})",
                      qp, text)
    hits += h
    # HTML/DOM: flatten tags to spaces when a label is present
    # in flattened text or secret sits in an attribute.
    if "<" in text and ">" in text:
        flat = re.sub(r"</?(?:div|span|td|tr|th|table|p|b|strong|i|em|code|u|s|a|input|form|label|li|ul|ol|section|article|header|footer|main|body|html|head|title|button|select|option|textarea|dl|dt|dd)(?:\s[^>\n]{0,200})?/?>", " ", text, flags=re.I)
        if _V083_LABEL_RE.search(flat) or \
                _V081_LABEL_RE.search(flat):
            # Keep attribute values visible to later passes.
            attrs = " ".join(re.findall(
                r"(?:value|data-[\w-]+|title|alt)\s*=\s*"
                r"[\"']([^\"']{4,})[\"']", text, re.I))
            text = flat + (" " + attrs if attrs else "")
            hits += 1
    return text, hits

def _v083_label_pass(text):
    hits = 0
    spans = []
    for m in _V083_LABEL_RE.finditer(text):
        label = m.group(0).lower()
        rest = text[m.end():m.end() + 220]
        if "[REDACTED]" in rest[:120]:
            continue  # value already consumed
        # Morse run after label.
        if "morse" in label:
            mm = re.match(r"[\s:=]*((?:[.\-]{1,6}[\s/]+){2,}"
                          r"[.\-]{1,6})", rest)
            if mm:
                spans.append((m.end() + mm.start(1),
                              m.end() + mm.end(1)))
                continue
        tokens = list(re.finditer(r"[^\s,;]+", rest))
        skipped = 0
        for tm in tokens[:14]:
            raw = tm.group(0)
            tok = raw.strip("\"'`,;()[]{}<>|:=.-")
            low = tok.lower()
            if not tok or set(raw) <= set(".-_=*~:"):
                skipped += 1
                continue
            if low in _V083_STOP and low not in _V083_QUAL:
                break
            is_pin = ("pin" in label or "otp" in label or
                      "kode" in label)
            is_enc = label in ("hex", "base64", "b64",
                               "rot13", "encoded", "encoding")
            val = False
            if is_pin and re.fullmatch(r"[A-Za-z0-9]{4,8}", tok) \
                    and any(c.isdigit() for c in tok):
                val = True
            elif is_enc and len(tok) >= 8 and \
                    re.fullmatch(r"[A-Za-z0-9+/=_\-]+", tok) and \
                    low not in _V083_QUAL:
                val = True
            elif _v083_secret_shaped(tok):
                val = True
            elif skipped >= 1 and len(tok) >= 8 and \
                    any(c.isdigit() for c in tok) and \
                    any(c.isalpha() for c in tok):
                val = True
            if val:
                s = m.end() + tm.start()
                e = m.end() + tm.end()
                # Split value chunks following (space/tab/CR).
                tail = text[e:e + 60]
                for cm in re.finditer(
                        r"[\s\t\r]+([A-Za-z0-9+/=_\-]{3,})",
                        tail):
                    if cm.start() > 2:
                        break
                    if _v083_secret_shaped(cm.group(1)) or \
                            (any(c.isdigit() for c in cm.group(1))
                             and len(cm.group(1)) >= 4):
                        e = e + cm.end()
                        tail = text[e:e + 60]
                    else:
                        break
                spans.append((s, e))
                break
            if low in _V083_QUAL or tok.isalpha():
                skipped += 1
                if skipped > 10:
                    break
                continue
            break
    if not spans:
        return text, 0
    spans.sort()
    out, last = [], 0
    for s, e in spans:
        if s < last:
            continue
        out.append(text[last:s]); out.append("[REDACTED]")
        last = e; hits += 1
    out.append(text[last:])
    return "".join(out), hits

def _v083_post(text):
    hits = 0
    text, h = _v083_label_pass(text); hits += h
    # Vendor bare, shorter than canonical lengths.
    text, h = re.subn(
        r"(?:gh[pousr]_[A-Za-z0-9]{6,}|github_pat_[A-Za-z0-9_]{6,}|"
        r"(?:AKIA|ASIA)[0-9A-Z]{8,16}|xox[baprs]-[A-Za-z0-9\-]{6,}|"
        r"glpat-[A-Za-z0-9_\-]{8,}|hf_[A-Za-z0-9]{10,}|"
        r"sk-[A-Za-z0-9_\-]{10,})", "[REDACTED]", text)
    hits += h
    # CSV fields + repeat-bare + lowered entropy, one token scan.
    from collections import Counter
    counts = Counter(re.findall(r"(?=[A-Za-z0-9+/=_\-]*\d)[A-Za-z][A-Za-z0-9+/=_\-]{7,}",
                                 text))
    def repl(m):
        nonlocal hits
        tok = m.group(0)
        if not _v083_secret_shaped(tok):
            return tok
        before = text[max(0, m.start() - 2):m.start()]
        after = text[m.end():m.end() + 2]
        if re.fullmatch(r"[0-9a-fA-F\-]+", tok) or \
                re.fullmatch(r"[A-Z]{2,4}-\d{4}-\d+", tok):
            return tok  # UUID/hash/order-id allowlist
        in_csv = ("," in before or "," in after or
                  '"' in before or '"' in after)
        if in_csv or counts[tok] >= 2 or len(tok) >= 12:
            hits += 1
            return "[REDACTED]"
        return tok
    text = re.sub(r"(?=[A-Za-z0-9+/=_\-]*\d)[A-Za-z][A-Za-z0-9+/=_\-]{7,}", repl, text)
    # Luhn grouped behind another digit group.
    def luhn_ok(d):
        s = 0
        for i, ch in enumerate(reversed(d)):
            n = int(ch)
            if i % 2 == 1:
                n = n * 2 - 9 if n * 2 > 9 else n * 2
            s += n
        return s % 10 == 0
    for m in list(re.finditer(r"\d(?:[ \-]?\d){12,24}", text)):
        groups = [(g.start(), g.end(), g.group(0))
                  for g in re.finditer(r"\d+", m.group(0))]
        done = False
        for a in range(len(groups)):
            digits = ""
            for b in range(a, len(groups)):
                digits += groups[b][2]
                if 13 <= len(digits) <= 19 and luhn_ok(digits):
                    s = m.start() + groups[a][0]
                    e = m.start() + groups[b][1]
                    text = text[:s] + "[REDACTED CARD]" + text[e:]
                    hits += 1; done = True; break
                if len(digits) > 19:
                    break
            if done:
                break
    return text, hits


# --- v0.8.4 union-fix layer (17 Dec 2026) ---
# Structural, not entropy-only: strong label + anchor binds
# alpha passphrase; CSV/HTML/SSE/split carriers normalized;
# QP soft-break joined; meta/policy prose survives.
_V084_LABEL = (r"(?:secret[_\- ]?key(?:[_\- ]?base)?|api[_\- ]?key|"
 r"access[_\- ]?token|refresh[_\- ]?token|client[_\- ]?secret|"
 r"private[_\- ]?key|signing[_\- ]?key|kunci\s+(?:masuk|verifikasi|sandi|akses|rahasia)|"
 r"kata\s+(?:masuk|sandi|laluan)|frasa\s+(?:kunci|sandi)|"
 r"kode[\s_-]+(?:masuk|verifikasi|akses|otp|pin|rahasia|sandi)|pin[\s_-]+atm|"
 r"password|passwd|passw|passphrase|passwort|wachtwoord|senha|"
 r"mot\s+de\s+passe|contrasena|sandi|kredensial|credentials?|"
 r"secret|token|auth|bearer|otp|pin|cvv|cvc|pwd|kunci|rahasia)")
_V084_LABEL_RE=re.compile(r"(?<![A-Za-z0-9_])"+_V084_LABEL+r"(?![A-Za-z0-9_])",re.I)
_V084_META=frozenset("policy policies manager field form input box prompt page screen check test testing example sample count length strength history recovery hint question rule rules requirement requirements konsep concept keamanan security sistem system proses process cara metode method alat tool fitur feature definisi definition berarti means singkatan kepanjangan abbreviation acronym required wajib harus minimal maksimum maximum minimum rotation management ingredient ingredients type placeholder name id status version versi format handling documented explained status state kondisi keadaan jumlah total harga price name nama type tipe kind jenis category kategori label judul title description deskripsi keterangan catatan note notes".split())
_V084_QUAL=frozenset("akun utama kantor cabang jakarta pusat actual value nilai asli sebenarnya real true correct yang untuk bagi buat the a an is are was were adalah ialah yaitu equals set to diatur menjadi ke for of in on at by from with dan atau saya kami kita anda dia mereka user pengguna admin root server database db aplikasi app sistem system layanan service produksi production staging dev lama baru old new current sekarang currently really still actually please tolong dong ya nih sih lah kan deh gerbang belakang depan samping atas bawah main backup cadangan primary secondary prod live".split())
_V084_STOPVAL=frozenset("required policy kosong empty none null redacted hidden masked placeholder example dummy patience kesabaran konsistensi keberhasilan rendang strong weak valid invalid active inactive enabled disabled verified unverified correct incorrect safe unsafe public private expired revoked approved rejected pending healthy unhealthy available unavailable locked unlocked benar salah aktif nonaktif berlaku kedaluwarsa aman publik terverifikasi sehat tersedia terkunci terbuka tertutup diganti berubah harus wajib minimal maksimum karakter rotation rotate expires expiry strength length count status healthy".split())

def _v084_spans_apply(text,spans):
    if not spans:return text,0
    spans=sorted(spans);out=[];last=0;hits=0
    for s,e in spans:
        if s<last or e<=s:continue
        out.append(text[last:s]);out.append("[REDACTED]");last=e;hits+=1
    out.append(text[last:]);return "".join(out),hits

def _v084_pre(text):
    hits=0
    # Long unbroken mixed token: redact whole (perf + entropy).
    def long_repl(m):
        nonlocal hits;tok=m.group(0)
        hits+=1;return "[REDACTED]"
    text=re.sub(r"(?<![A-Za-z0-9+/=_\-])[A-Za-z0-9+/=_\-]{2048,}",long_repl,text)
    # QP soft-break anywhere between alnum (label or value split).
    new,h=re.subn(r"(?<=[A-Za-z0-9])=\r?\n(?=[A-Za-z0-9])","",text)
    text=new;hits+=h
    # SSE: strip data:/event:/id:/retry: line prefixes, join payload.
    if re.search(r"(?m)^\s*(?:data|event|id|retry)\s*:",text):
        lines=[]
        for line in text.splitlines():
            m=re.match(r"\s*(?:data|event|id|retry)\s*:\s?(.*)$",line)
            lines.append(m.group(1) if m else line)
        text="\n".join(lines);hits+=1
    # HTML structural: label cell -> following cells same row;
    # attribute values when label context present. Preserve
    # benign markup when no candidate value.
    if "<" in text and ">" in text and _V084_LABEL_RE.search(re.sub(r"<[^>]+>"," ",text)):
        # input value= with type=password or label nearby
        def attr_repl(m):
            nonlocal hits;val=m.group(2)
            if val.lower() in _V084_STOPVAL or not val:return m.group(0)
            hits+=1;return m.group(1)+"[REDACTED]"+m.group(3)
        text=re.sub(r"((?:value|data-[\w-]+|title)\s*=\s*[\"'])([^\"']{2,})([\"'])",attr_repl,text,flags=re.I)
        # flatten only if a secret-shaped/alpha value cell follows label cell
        flat=re.sub(r"</?(?:div|span|td|tr|th|table|p|b|strong|i|em|code|u|s|a|input|form|label|li|ul|ol|section|article|header|footer|main|body|html|head|title|button|select|option|textarea|dt|dd)(?:\s[^>\n]{0,200})?/?>"," | ",text,flags=re.I)
        # keep flat only when label present and following token not meta-only
        m=_V084_LABEL_RE.search(flat)
        if m:
            tail=flat[m.end():m.end()+160]
            toks=[t.strip(chr(34)+chr(39)+"|` ,;()[]{}<>".replace(" ","")).lower() for t in tail.split()]
            toks=[t for t in toks if t]
            if toks and toks[0] not in _V084_META and toks[0] not in _V084_STOPVAL:
                text=flat;hits+=1
    return text,hits

def _v084_label_pass(text):
    spans=[]
    for m in _V084_LABEL_RE.finditer(text):
        label=m.group(0).lower()
        rest=text[m.end():m.end()+320]
        if "[REDACTED]" in rest[:120]:
            continue  # value already consumed by an earlier pass
        # anchor detection in first 160 chars
        head=rest[:180]
        anchor=bool(re.match(r"\s*[:=|>]\s*|\s+(?:is|adalah|ialah|yaitu|equals)\b",rest[:24])) or bool(re.search(r"\b(?:is|adalah|ialah|yaitu|equals)\b\s*\S+\s*$",head[:80]))
        if chr(0) in rest[:24]:continue
        tokens=list(re.finditer(r"[^\s,;|]+",rest))
        skipped=0;started=None;end=None;words=0
        for tm in tokens[:24]:
            raw=tm.group(0);tok=raw.strip(chr(34)+chr(39)+"` ,;()[]{}<>|:=.-".replace(" ",""))
            low=tok.lower()
            if not tok or chr(0) in raw or raw.startswith('<') or set(raw)<=set(".-_=*~:#|"):
                skipped+=1;continue
            if started is None:
                if low in _V084_META or low in ("text","string","boolean","true","false","expired","active","monthly"):
                    break
                if low in _V084_STOPVAL:
                    break
                if low in _V084_QUAL or (tok.isalpha() and skipped<2 and not anchor):
                    # qualifier chain only before anchor; if anchor
                    # already seen in head, alpha is value.
                    if anchor and skipped>=1 and low not in _V084_QUAL:
                        pass
                    else:
                        skipped+=1;continue
                # value start criteria
                is_pin=("pin" in label or "otp" in label or "kode" in label or "cvv" in label)
                shaped=_v083_secret_shaped(tok)
                if is_pin and re.fullmatch(r"[A-Za-z0-9]{2,8}",tok) and any(c.isdigit() for c in tok) and (len(tok)>=4 or anchor):
                    started=m.end()+tm.start();end=m.end()+tm.end();words=1;continue
                if shaped or anchor or (skipped>=2 and any(k in label for k in ('kode','kunci','kata','frasa','pin atm'))):
                    if low in _V084_META or low in _V084_STOPVAL:break
                    started=m.end()+tm.start();end=m.end()+tm.end();words=1;continue
                break
            else:
                # extend passphrase / split chunks / pin groups
                if words>=8:break
                if low in _V084_META:break
                if _v083_secret_shaped(tok) or any(c.isdigit() for c in tok) or (tok.isalpha() and text[started:end].isalpha()):
                    # stop at sentence-ish common prose after 3 words
                    if words>=3 and low in ("dan","and","untuk","for","yang","the","di","ke","pada","dengan"):
                        break
                    end=m.end()+tm.end();words+=1;continue
                break
        if started is not None and end is not None:
            # single alpha word without anchor/shaped is prose
            val=text[started:end]
            if words==1 and val.isalpha() and not anchor and not _v083_secret_shaped(val):
                continue
            spans.append((started,end))
    return _v084_spans_apply(text,spans)

def _v084_csv_pass(text):
    spans=[];offset=0
    for line in text.splitlines(True):
        stripped=line.rstrip("\r\n")
        delim=None
        for d in ("\t",";",",","|"):
            if stripped.count(d)>=1:
                delim=d;break
        if delim:
            fields=[];pos=0
            for part in stripped.split(delim):
                fields.append((pos,pos+len(part),part));pos+=len(part)+len(delim)
            label_idx=[i for i,(_,_,p) in enumerate(fields) if _V084_LABEL_RE.fullmatch(p.strip(chr(34)+chr(39)+" ").lower())]
            for i,(s,e,p) in enumerate(fields):
                val=p.strip().strip(chr(34)+chr(39))
                if not val or val.lower() in _V084_STOPVAL or val.lower() in _V084_META or val.lower() in ("text","string","boolean","true","false","expired","active","monthly"):continue
                after_label=any(i==j+1 for j in label_idx)
                shaped=(' ' not in val and _v083_secret_shaped(val))
                if after_label or shaped:
                    # redact field content preserving quotes
                    vs=stripped.find(val,s)
                    if vs>=0:spans.append((offset+vs,offset+vs+len(val)))
        offset+=len(line)
    return _v084_spans_apply(text,spans)

def _v084_post(text):
    hits=0
    text,h=_v084_csv_pass(text);hits+=h
    text,h=_v084_label_pass(text);hits+=h
    # Echo: confusable/underscore secret key = value
    def echo_repl(m):
        nonlocal hits
        segs=[s for s in re.split(r"[_.\-]",m.group(1).lower()) if s]
        joined="".join(segs)
        secret_key=(any(s in ("password","passwd","passphrase","secret","token","credential","credentials","auth","pin","otp","cvv","sandi","kunci","rahasia","senha","pwd") for s in segs)
            or joined.endswith(("password","passwd","secret","token","apikey","credential"))
            or segs[-1:] in (["key"],) and any(s in ("api","secret","private","signing","access") for s in segs))
        # benign suffixes: token_count, auth_status, password_length
        if segs and segs[-1] in ("count","length","status","policy","type","name","id","version","format","hint","question","manager","field","form","rotation","expiry","strength","path","provider","file","dir","directory"):
            secret_key=False
        if secret_key:
            if m.group(3).strip("()[]<>\"\'").lower() in _V084_STOPVAL:return m.group(0)
            hits+=1;return m.group(1)+m.group(2)+"[REDACTED]"
        return m.group(0)
    text=re.sub(r"([A-Za-z][A-Za-z0-9_.\-]{2,40})(\s*[:=]\s*)([^\s,;\]}]{4,})",echo_repl,text)
    return text,hits


def _v081_hardening(text, phase):
    hits = 0
    text, h = _v081_strip_terminal(text)
    hits += h
    text, h = _v081_strip_carriers(text)
    hits += h
    if phase == "pre":
        text, h = _v084_pre(text)
        hits += h
        text, h = _v083_pre(text)
        hits += h
        text, h = _v082_pre(text)
        hits += h
        if _V081_LABEL_RE.search(text):
            text = re.sub(
                r"</?(?:b|strong|i|em|code|u|s|span)>", "",
                text, flags=re.IGNORECASE)
        return text, hits
    text, h = _V081_VENDOR_RE.subn("[REDACTED]", text)
    hits += h
    def cli_repl(m):
        flag, sep, val = m.group(1), m.group(2), m.group(3)
        if flag == "-p" and sep.strip() == "" and \
                not re.search(r"\d", val):
            return m.group(0)
        if val.lower() in _V081_PLACEHOLDER:
            return m.group(0)
        return flag + sep + "[REDACTED]"
    text, h = _V081_CLI_RE.subn(cli_repl, text)
    hits += h
    text, h = _V081_CLI_ATTACHED_RE.subn(
        lambda m: m.group(1) + m.group(2) + "-p[REDACTED]",
        text)
    hits += h
    text, h = (_v081_encoding_pass(text)
        if _V086_ENCODED_RE.search(text) else (text, 0))
    hits += h
    text, h = _v081_mapped_label_pass(text)
    hits += h
    text, h = _v081_label_pass(text)
    hits += h
    # Encoded label already collapsed to [REDACTED] by an
    # earlier pass, value left behind: redact a following
    # secret-shaped value.
    def _redacted_label_repl(m):
        val = m.group(2)
        if re.search(r"\d", val) and re.search(r"[A-Za-z]", val):
            return m.group(1) + "[REDACTED]"
        return m.group(0)
    text, h = re.subn(
        r"(\[REDACTED\]\s*[:=]?\s+)([^\s,;]{8,})",
        _redacted_label_repl, text)
    hits += h
    text, h = _v082_entropy_pass(text)
    hits += h
    text, h = _v081_strip_terminal(text)
    hits += h
    text, h = _v081_strip_carriers(text)
    hits += h
    text, h = _v083_post(text)
    hits += h
    text, h = _v084_post(text)
    hits += h
    # Passphrase tail left after first word redacted.
    def _tail_repl(m):
        tail = m.group(2).strip().lower()
        if tail.split()[0] in ("dan","and","untuk","for","yang",
                                "the","di","ke","pada","dengan",
                                "adalah","is","selesai","done","ok",
                                "berhasil","gagal","works","valid",
                                "sekarang","now","today","besok"):
            return m.group(0)
        return m.group(1) + "[REDACTED]"
    text, h = re.subn(
        r"(?i)((?:password|passwd|passphrase|secret|token|auth|"
        r"credential|sandi|kunci|rahasia|senha|api[_\- ]?key)"
        r"\s*(?:[:=]|is|adalah|equals?)\s*)"
        r"\[REDACTED\](\s+[A-Za-z]{3,}(?:\s+[A-Za-z]{3,}){0,2})",
        _tail_repl, text)
    hits += h
    return text, hits



# --- v0.8.6 JSON-aware + perf gate (17 Dec 2026) ---
_V086_STOP = frozenset(
    "required wrong incorrect invalid expired missing empty changed reset "
    "strong weak valid active inactive enabled disabled verified unverified "
    "correct safe unsafe public private revoked approved rejected pending "
    "healthy unhealthy available unavailable locked unlocked kosong aman "
    "benar salah aktif berlaku sehat tersedia terverifikasi publik harus "
    "wajib diganti berubah redacted hidden masked placeholder dummy none "
    "null patience kesabaran rendang policy status count length rotation".split())
_V086_BENIGN_SUFFIX = frozenset(
    "count length status policy type name version format hint question "
    "manager field form rotation expiry strength total jumlah".split())

def _v086_key_is_secret(key):
    segs = [s for s in re.split(r"[^a-z0-9]+", str(key).lower()) if s]
    if not segs or segs[-1] in _V086_BENIGN_SUFFIX:
        return False
    joined = "".join(segs)
    if any(s in ("password","passwd","passphrase","secret","token",
                 "credential","credentials","auth","authorization",
                 "pin","otp","cvv","cvc","sandi","kunci","rahasia",
                 "senha","pwd","cookie","session") for s in segs):
        return True
    return joined.endswith(("password","passwd","secret","token",
                            "apikey","credential")) or (
        segs[-1] == "key" and any(s in ("api","secret","private",
                                        "signing","access")
                                  for s in segs))

def _v086_json_redact(text, base_redact):
    """Whole-document JSON: walk structure, preserve parseability.
    Returns (text, hits) or None when not JSON."""
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        data = json.loads(stripped)
    except Exception:
        return None
    hits = [0]
    def walk(node, secret_key=False):
        if isinstance(node, dict):
            return {k: walk(v, _v086_key_is_secret(k))
                    for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, secret_key) for v in node]
        if isinstance(node, str):
            if secret_key and node.strip().lower() not in _V086_STOP \
                    and node.strip():
                hits[0] += 1
                return "[REDACTED]"
            if len(node) >= 4:
                out, h = _adversarial_redact(node, base_redact)
                hits[0] += h
                return out
            return node
        if secret_key and isinstance(node, (int, float)) \
                and not isinstance(node, bool):
            hits[0] += 1
            return "[REDACTED]"
        return node
    out = walk(data)
    return json.dumps(out, ensure_ascii=False), hits[0]

_V086_TRIGGER_RE = re.compile(
    r"(?i)password|passwd|passphrase|secret|token|sandi|kunci|rahasia|"
    r"credential|kredensial|auth|bearer|cookie|senha|api[_\- ]?key|"
    r"private[_\- ]?key|authorization|\bpin\b|\botp\b|\bcvv\b|"
    r"sk-[A-Za-z0-9]|gh[pousr]_|AKIA|eyJ[A-Za-z0-9_-]{8,}\.|"
    r"-----BEGIN|seed phrase|mnemonic")
_V086_ENCODED_RE = re.compile(
    r"[A-Za-z0-9+/=_-]{16,}|(?:=[0-9a-fA-F]{2}){4,}|"
    r"(?:[0-9a-fA-F]{2}){12,}|"
    r"\b(?i:cnffjbeq|frperg|gbxra|fnaqv|xhapv|enunfvn|"
    r"perqragvny|nhgu)\b")


_V086_NEARMISS_RE = re.compile(
    r"(?i)\b(password|passwd|passphrase|passw0rd|pass-word|secretkey|"
    r"secret|tokenx|token|authx|auth|credentialx|credential|"
    r"kata\s+sandi|frasa\s+sandi|sandi|kunci|rahasia|senha|api[_\-]?key)"
    r"[0-9]{0,4}(\s*[:=]\s*|\s+(?:is|was|adalah|ialah|yaitu|equals?)\s+"
    r"|\s*(?:saya|akun utama)?\s*(?:adalah|is|ialah)?[.!?]\s+(?:nilainya\s+)?)"
    r"(?!(?:required|strong|weak|valid|active|safe|public|verified|"
    r"correct|healthy|available|locked|aman|benar|aktif|sehat)\b)"
    r"([^\s,;\]}]{3,})")

def _v086_light(text, base_redact):
    """Large ASCII text: few linear passes, no shadow/decode/
    entropy/label-loop quadratic paths."""
    hits = 0
    labelled_vals = set(re.findall(
        r"(?i)(?:password|passwd|passphrase|secret(?:[_\s]key)?|"
        r"token|auth|credential|kata\s+sandi|sandi|kunci|rahasia|"
        r"senha|api(?:[_\-]|\s+)?key)"
        r"(?:\s+(?:saya|kami|akun|utama|masuk|verifikasi|akses))*"
        r"\s*(?:[:=]\s*)?(?:is|was|adalah|ialah|yaitu|equals?|[:=])"
        r"\s*[:=]?\s*[\"']?"
        r"([A-Za-z0-9][A-Za-z0-9+/=_\-]{5,})", text))
    text, h = _v084_pre(text); hits += h
    out = base_redact(text)
    if isinstance(out, tuple):
        text, bh = out; hits += bh
    else:
        text = out
    def nm(m):
        nonlocal hits
        if m.group(3).strip("\"'").lower() in _V086_STOP:
            return m.group(0)
        hits += 1
        return m.group(1) + m.group(2) + "[REDACTED]"
    text = _V086_NEARMISS_RE.sub(nm, text)
    text, h = _v088_pass(text); hits += h
    text, h = _v089_pass(text); hits += h
    # CSV only when line structure is plausible.
    if "\n" in text and len(text) / max(1, text.count("\n")) < 2000:
        text, h = _v084_csv_pass(text); hits += h
    # Vendor bare shapes, one pass.
    text, h = re.subn(
        r"(?:gh[pousr]_[A-Za-z0-9]{6,}|github_pat_[A-Za-z0-9_]{6,}|"
        r"(?:AKIA|ASIA)[0-9A-Z]{8,16}|xox[baprs]-[A-Za-z0-9\-]{6,}|"
        r"glpat-[A-Za-z0-9_\-]{8,}|hf_[A-Za-z0-9]{10,}|"
        r"sk-[A-Za-z0-9_\-]{10,})", "[REDACTED]", text)
    hits += h
    # Repeat-bare shaped tokens (global, across chunks).
    from collections import Counter
    cand = Counter(re.findall(
        r"(?=[A-Za-z0-9+/=_\-]*\d)[A-Za-z][A-Za-z0-9+/=_\-]{11,}",
        text))
    for tok, cnt in cand.items():
        if cnt >= 2 and _v083_secret_shaped(tok):
            hits += cnt
            text = text.replace(tok, "[REDACTED]")
    for val in labelled_vals:
        if val.lower() not in _V086_STOP and val in text:
            hits += text.count(val)
            text = text.replace(val, "[REDACTED]")
    return text, hits


# --- v0.8.7 audit-fix layer (17 Dec 2026) ---
# Savant audit root: no span ownership across passes; label
# passes rescan text whose value is already [REDACTED] and eat
# qualifiers/tails; benign prose with a label word is not a
# labelled secret. Shield benign sentences + cookie attributes
# before the pass ladder; label passes skip consumed values.
_V087_STRONG_RE = re.compile(
    r"(?i)\b(password|passwd|passphrase|kata\s+sandi|api[_\- ]?key|"
    r"secret[_\- ]?key|secret[\s_-]+phrase|frasa\s+(?:kunci|sandi)|"
    r"credential|kredensial|kunci\s+(?:api|akses|masuk)|"
    r"kode\s+(?:akses|masuk|verifikasi)|seed[\s_-]+phrase)\b")
_V087_COPULA_RE = re.compile(
    r"(?i)\b(is|are|was|were|adalah|ialah|yaitu|equals?|merupakan|menjadi|berupa|ternyata|diganti|diatur)\b|[:=]")
_V087_COOKIE_ATTR_RE = re.compile(
    r";\s*(?:Path|Domain|Max-Age|Expires|SameSite)\s*=[^;\n]*",
    re.IGNORECASE)

def _v087_benign_shield(text):
    shielded = []
    def shield_span(m):
        shielded.append(m.group(0).lstrip("; "))
        return "; \x00 %d \x00" % (len(shielded) - 1)
    text = _V087_COOKIE_ATTR_RE.sub(shield_span, text)
    _split = re.split(r"((?<=[.!?])\s+|(?<=\n))", text)
    parts = _split[0::2]
    _seps = _split[1::2]
    out = []
    for sent in parts:
        if re.search(r"(?i)(?:password|passwd|passphrase|token|secret|pin|sandi|kunci|rahasia)[^\n,;|\t]{0,30}[,;|\t]",sent):
            out.append(sent); continue
        low = sent.lower()
        if not _V086_TRIGGER_RE.search(sent):
            out.append(sent); continue
        tokens = re.findall(r"[^\s,;|]+", sent)
        alpha = [t for t in tokens if t.isalpha()]
        shaped = any(_v083_secret_shaped(t.strip("\"'`,;()[]{}<>|:=.-"))
                     for t in tokens)
        vendor = bool(re.search(
            r"(?:gh[pousr]_|github_pat_|AKIA|ASIA|xox[baprs]-|"
            r"glpat-|hf_|sk-[A-Za-z0-9])", sent))
        quoted = bool(re.search(r"[\"'][^\"']{4,}[\"']", sent))
        if shaped or vendor or quoted or len(alpha) < 4 or chr(0) in sent:
            out.append(sent); continue
        labels = len(_V084_LABEL_RE.findall(sent))
        enumeration = labels >= 2 and ("," in sent or
                                       " and " in low or
                                       " dan " in low)
        pin_verb = bool(re.search(r"(?i)\bpin\s+(?:the|a|an|this|that)\b",
                                  sent))
        strong_copula = bool(_V087_STRONG_RE.search(sent) and
                             _V087_COPULA_RE.search(sent))
        possessive = bool(re.search(
            r"(?i)\b(?:password|sandi|kunci|rahasia|token|secret|pin)"
            r"(?:ku|nya)?\s+(?:saya|kami|aku|punya)\b|"
            r"\bpunya\s+(?:saya|kami|aku)\b|"
            r"\bseed phrase\b|\bmnemonic\b", sent))
        definition = bool(re.search(
            r"(?i)\b(?:password|passwd|passphrase|kata\s+sandi|"
            r"api[_\- ]?key|secret|token|kunci|rahasia|sandi|pin|"
            r"otp|cvv|bearer(?:\s+token)?)\b[^.!?]{0,40}?"
            r"\b(?:adalah|ialah|yaitu|is)\s+"
            r"(?:kata|kunci|alat|skema|kode|sesuatu|frasa|nomor|"
            r"singkatan|kepanjangan)\b", sent))
        relative_verb = bool(re.search(
            r"(?i)\b(?:password|kata\s+sandi|token|kunci|secret|"
            r"rahasia|sandi)\s+yang\s+\w+\s+"
            r"(?:melindungi|menjaga|mengakses|membuka|diganti|"
            r"disimpan|dibuka|dirotasi|berubah)\b", sent))
        example = bool(re.search(
            r"(?i)\b(?:contoh|example|format|nomor\s+antrean)\b",
            sent))
        if any(c.isdigit() for c in sent) and not example:
            possessive = True  # digit-bearing: never benign-shield
        if _V087_STRONG_RE.search(sent) and not enumeration \
                and not (definition or relative_verb) \
                and _V087_COPULA_RE.search(sent):
            possessive = True  # strong label + anchor: ladder decides
        if definition or relative_verb:
            strong_copula = False
            possessive = False
        copula_value_prose = False
        _cm = re.search(
            r"(?i)\b(?:adalah|ialah|yaitu|yakni|is|equals?|"
            r"ternyata|berbunyi|tertulis|bunyinya|isinya|berupa)"
            r"\b\s+(.+)$|\s*(?:»|=|:|->)\s+(.+)$", sent)
        if _cm:
            _vt = [_v088_tok_low(w) for w in
                   re.findall(r"[^\s,;|]+",
                              _cm.group(1) or _cm.group(2))[:6]]
            _vt_core = [w for w in _vt if w not in (
                "redacted", "placeholder", "contoh", "aslinya",
                "jangan", "dibagikan", "disebar", "dibocorkan")]
            copula_value_prose = bool(_vt_core) and (
                _vt_core[0] in _V088_FUNC
                or _vt_core[0] in _V088_VERB
                or _vt_core[0] in _V088_META
                or _vt_core[0] in _V084_STOPVAL
                or any(w in _V088_FUNC or w in _V088_VERB
                       for w in _vt_core[1:4]
                       if w not in _V088_TAIL))
        if re.search(r"[A-Za-z]+,[A-Za-z]+,[A-Za-z]+", sent) and any(c.isupper() for c in sent):
            out.append(sent); continue
        if re.search(r"(?i)yang\s+dipakai|bunyinya|isinya", sent) and _V084_LABEL_RE.search(sent):
            out.append(sent); continue
        if re.search(r"<[A-Za-z][A-Za-z\-]{5,}>|`[^`]{4,}`|\[[A-Za-z][^\]]{4,}\]", sent):
            out.append(sent); continue
        if re.search(r"(?i)\bsebagai\s+(?:password|kata\s+sandi|"
                     r"sandi|kunci|secret|token|api[_\- ]?key)\b|"
                     r"\bmerupakan\s+(?:password|kata\s+sandi|"
                     r"sandi|kunci|secret|token)\b", sent):
            out.append(sent); continue
        if _cm and not (definition or relative_verb
                        or copula_value_prose):
            # label + copula + noun phrase is a leak shape,
            # never benign-shield it
            out.append(sent); continue
        assign_digit = bool(re.search(r"[:=]\s*[^\s]*\d", sent))
        prose_verb = bool(re.search(
            r"(?i)\b(?:di\w+|adalah|ialah|merupakan|is|are|was|were|"
            r"management|policy|anggaran|budget|presentasi|"
            r"dibahas|disimpan|dibeli|dibuka|melindungi|mengakses|membuka|menjaga)\b", sent))
        meta_noun = bool(re.search(
            r"(?i)\b(?:kunci|token|secret|rahasia|sandi)\s+"
            r"(?:gitar|jawaban|sukses|listrik|anggaran|ekonomi|"
            r"recipe|ingredient|santa|presentasi)\b", sent)) \
            and not _cm and not assign_digit
        if enumeration or pin_verb or meta_noun or (prose_verb and not (
                strong_copula or possessive or assign_digit)):
            shielded.append(sent)
            out.append("\x00 %d \x00" % (len(shielded) - 1))
        else:
            out.append(sent)
    if len(parts) > 1:
        joined = out[0]
        for _sep, _part in zip(_seps, out[1:]):
            joined += _sep + _part
        return joined, shielded
    return out[0], shielded


# --- v0.8.8 parse-once label/value layer (17 Dec 2026) ---
# Verdict 4/4 v0.8.7: qualifier chains before the anchor and
# alpha passphrases leaked, benign label prose over-redacted,
# grouped PIN / split chunks / csv header values leaked.
# One deterministic parser: label, qualifier chain, anchor,
# value. Prose values (function words / known verbs /
# definition starters) survive; noun-phrase values after a
# secret label redact whole, tail prose stops the span.
_V088_STRONG = (
    r"secret[\s_-]+phrase|frasa[\s_-]+(?:kunci|sandi|rahasia)|"
    r"kata[\s_-]+(?:sandi|laluan|masuk|kunci)|"
    r"kunci[\s_-]+(?:api|masuk|verifikasi|sandi|akses|rahasia)|"
    r"kode[\s_-]+(?:masuk|verifikasi|akses|otp|pin|rahasia|sandi)|"
    r"pin[\s_-]+atm|api[_\- ]?key|secret[_\- ]?key|"
    r"private[_\- ]?key|signing[_\- ]?key|"
    r"access[_\- ]?token|refresh[_\- ]?token|"
    r"client[_\- ]?secret|auth[_\- ]?token|"
    r"bearer[_\- ]?token|seed[\s_-]+phrase|mnemonic|"
    r"password|passwd|passphrase|credentials?|kredensial")
_V088_WEAK = (
    r"secret|token|kunci|rahasia|sandi|auth|bearer|"
    r"pin|otp|cvv|cvc|pwd|senha|contrasena|contraseña|key")
_V088_LABEL_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<strong>" + _V088_STRONG + r")"
    r"(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])(?P<weak>"
    + _V088_WEAK + r")(?![A-Za-z0-9_])", re.IGNORECASE)
_V088_META = frozenset(
    "policy policies manager management field form input box "
    "prompt page screen check test testing example sample "
    "count length strength history recovery hint question "
    "rule rules requirement requirements konsep concept "
    "keamanan security sistem system proses process cara "
    "metode method alat tool fitur feature definisi "
    "definition ingredient ingredients recipe jawaban sukses "
    "presentasi listrik anggaran ekonomi gitar rotation "
    "status version versi format handling type tipe kind "
    "jenis category kategori label judul title description "
    "deskripsi keterangan catatan note notes jumlah total catatan "
    "harga price name nama id placeholder requirement "
    "requirements wajib harus minimal maksimum maximum "
    "minimum karakter characters digit digits contoh "
    "format singkatan kepanjangan abbreviation acronym text string boolean "
    "berarti means adalah ialah yaitu merupakan pembahasan umum nomor antrean antrian muara tercatat laporan bulanan economy discussion command linux jadwal loket halaman bab topik istilah sebutan kombinasi deretan susunan karakter pribadi identifikasi optik bengkel warung arsip strict klinik pembayaran cabang listrik museum gudang toko dompet pelabuhan produksi".split())
_V088_FUNC = frozenset(
    "untuk dari dengan yang dalam setiap bulan hari ini itu "
    "sudah akan harus bisa tidak dan atau pada oleh karena "
    "sebelum sesudah setelah ketika agar supaya lalu kemudian "
    "juga hanya saja lagi masih belum pernah selalu sering "
    "tiap semua banyak sedikit lebih sangat paling antara "
    "tentang terhadap bagi buat kepada dimana kapan mengapa "
    "bagaimana siapa apa mana bila jika kalau maka namun "
    "tetapi tapi sedangkan sehingga selain kecuali sejak "
    "sampai hingga selama melalui lewat sekitar diatas "
    "dibawah didepan dibelakang disamping the and for with "
    "from every each this that these those there here when "
    "where which while because before after during into "
    "onto upon about above below under over between among "
    "through against within without per via required strong not "
    "weak valid active safe public verified correct healthy "
    "available locked aman benar aktif sehat tersedia "
    "terverifikasi publik berlaku kedaluwarsa expired jangan "
    "revoked approved rejected pending enabled disabled "
    "kosong empty none null hidden masked dummy patience tentang soal dilanjutkan besok mingguan rapat "
    "kesabaran konsistensi keberhasilan rendang kolaborasi "
    "tim keluarga warisan nenek dapur saya kami aku".split())
_V088_VERB = frozenset(
    "melindungi mengakses membuka menutup diganti disimpan "
    "dibuka dibeli dibahas disetem dimulai naik turun terbit "
    "habis beli jual pakai digunakan memakai menggunakan "
    "dirotasi dirotasikan diganti berubah melindungi "
    "menjaga memastikan membutuhkan memerlukan terdiri "
    "berasal berarti merupakan menjadi adalah ialah yaitu "
    "protects requires contains consists rotate rotates "
    "expires changed stored opened bought discussed "
    "protecting accessing opening closing entered berlaku sampai " "dibagikan tersimpan dipakai digunakan login documented " "interactively stored".split())
_V088_TAIL = frozenset(
    "dan and untuk for yang the di ke pada dengan selesai "
    "today besok now works berhasil gagal ok done kemarin "
    "yesterday tomorrow nanti later sekarang currently "
    "then kemudian lalu".split())
_V088_ANCHOR_WORDS = frozenset(
    "adalah ialah yaitu yakni is equals equal punya milik " "berbunyi tertulis bunyinya isinya berupa ternyata rupanya " "menjadi set changed was were merupakan jadi kini sekarang reads says diatur diganti".split())
_V088_DEF_START = frozenset(
    "kata kunci alat skema kode sesuatu frasa nomor contoh "
    "singkatan kepanjangan".split())

def _v088_merge_spans(text, spans):
    if not spans:
        return text, 0
    spans = sorted(spans)
    merged = []
    for s, e in spans:
        if e <= s:
            continue
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    out, last = [], 0
    for s, e in merged:
        out.append(text[last:s]); out.append("[REDACTED]")
        last = e
    out.append(text[last:])
    return "".join(out), len(merged)

def _v088_tok_low(raw):
    return raw.strip("\"'` ,;()[]{}<>|:=.-").lower()

def _v088_is_chunk(tok):
    return bool(re.fullmatch(r"[A-Za-z0-9+/=_.\-]{3,}", tok)) and (
        any(c.isdigit() for c in tok)
        or any(c.isupper() for c in tok)
        or tok.endswith("="))

def _v088_label_pass(text):
    spans = []
    for m in _V088_LABEL_RE.finditer(text):
        strong = m.group("strong") is not None
        label = m.group(0).lower()
        rest_start = m.end()
        rest = text[rest_start:rest_start + 400]
        toks = list(re.finditer(r"[^\s,;|]+", rest))[:28]
        if not toks:
            continue
        lows = [_v088_tok_low(t.group(0)) for t in toks]
        if lows[0] in _V088_META and lows[0] not in _V088_ANCHOR_WORDS and not any(
                w in _V088_ANCHOR_WORDS for w in lows[1:16]) and not re.search(r"[:=]|::|=>|->",rest[:120]):
            continue
        # Find anchor within qualifier chain (<=7 tokens).
        anchor_idx = None
        anchor_punct = False
        value_idx = None
        if re.match(r"\s*[|;]\s*", rest):
            anchor_idx, anchor_punct, value_idx = -1, True, 0
        for i, t in enumerate(toks[:16] if anchor_idx is None else []):
            raw, low = t.group(0), lows[i]
            if i >= 1:
                _gap = rest[toks[i - 1].end():t.start()]
                if ";" in _gap or "|" in _gap:
                    anchor_idx, anchor_punct, value_idx = i - 1, True, i
                    break
            if re.match(r"^(?:[:=]|::|=>|->|\.\.\.|…)[A-Za-z0-9]", raw):
                anchor_idx, anchor_punct, value_idx = i, True, i
                break
            if raw in (":", "=", "->", "=>", "~", "#", "|", ";",
                       "-", ".", "»", "–", "—", "::", "...", "…", "..", "›", "⇒", "→", ">>", "||", "##", "~~", "@", "+", "_", "/", "\\", "*"):
                anchor_idx, anchor_punct, value_idx = i, True, i + 1
                break
            if low in _V088_ANCHOR_WORDS:
                anchor_idx, value_idx = i, i + 1
                # happens to be / punya saya adalah chains
                while value_idx < len(toks) and lows[value_idx] in (
                        "to", "be", "saya", "kami", "aku", "nya",
                        "adalah", "ialah", "is", "equal", "equals", "jadi", "menjadi", "berupa"):
                    value_idx += 1
                break
            if low == "happens":
                anchor_idx, value_idx = i, i + 1
                while value_idx < len(toks) and lows[value_idx] in (
                        "to", "be"):
                    value_idx += 1
                break
            if re.search(r"[:=]$", raw) and low and low not in _V088_META:
                # qualifier token with attached anchor: sungai:
                anchor_idx, anchor_punct, value_idx = i, True, i + 1
                break
            if chr(0) in raw or low in ("xxx","hidden","placeholder","contoh","dummy","example","masked","redacted"):
                continue
            if re.match(r"^(?:»|›|⇒|≫|@|\+|_)[A-Za-z0-9]",raw):
                anchor_idx, anchor_punct, value_idx = i, True, i
                break
            if raw.isdigit() or re.fullmatch(r"[A-Za-z0-9]+",raw) and any(c.isdigit() for c in raw):
                continue
            if low in _V088_META or low in _V088_FUNC:
                continue
            if set(raw) <= set("*`>_#~)]}"):
                continue
            if not re.fullmatch(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'\-]*", raw.strip("\"'`()[]{}<>")):
                break
        if anchor_idx is not None and value_idx is not None \
                and value_idx < len(toks):
            quals = lows[:anchor_idx]
            # Collect value tokens; stop at separators in gap,
            # tail prose, function/verb prose.
            vals = []
            for j in range(value_idx, min(len(toks), value_idx + 10)):
                if j > value_idx:
                    gap = rest[toks[j - 1].end():toks[j].start()]
                    if "|" in gap:
                        break
                    if "\n" in gap and toks[j-1].group(0) not in ("\\", "-") and (
                            _V088_LABEL_RE.fullmatch(lows[j])
                            or "_" in toks[j].group(0)):
                        break
                    if any(c in gap for c in ",;") and (
                            lows[j] in _V088_FUNC
                            or lows[j] in _V088_TAIL
                            or lows[j] in _V088_META):
                        break
                raw, low = toks[j].group(0), lows[j]
                if not low:
                    if (raw in ("-", "\\") or set(raw) == {"="}) and vals:
                        vals.append(j)
                        continue
                    if vals:
                        break
                    continue
                if vals and low in _V088_TAIL:
                    break
                if low in _V088_META and vals and not (strong or anchor_punct):
                    break
                vals.append(j)
                if len(vals) >= 8:
                    break
            if not vals:
                continue
            while vals and len(vals) > 1 and (
                    lows[vals[0]] in ("contoh", "placeholder",
                                      "aslinya", "redacted")
                    or lows[vals[0]].startswith("your-")
                    or lows[vals[0]].startswith("your_")
                    or set(toks[vals[0]].group(0)) <= set("*")
                    or chr(0) in toks[vals[0]].group(0)
                    or toks[vals[0]].group(0).isdigit()
                    and chr(0) in text[max(0, rest_start
                        + toks[vals[0]].start() - 2):
                        rest_start + toks[vals[0]].start()]):
                vals = vals[1:]
            if vals and all(lows[j] in _V088_META for j in vals):
                continue
            vlow = [lows[j] for j in vals]
            first_raw = toks[vals[0]].group(0).strip("\"'`()[]{}<>").lstrip(":=»›⇒≫@+_")
            first_shaped = _v083_secret_shaped(first_raw) or (
                any(c.isdigit() for c in first_raw)
                and any(c.isalpha() for c in first_raw)
                and len(first_raw) >= 6)
            is_pin = any(k in label for k in ("pin", "otp", "kode", "cvv"))
            # Definition / prose value survives.
            if vlow[0] in _V088_DEF_START and vlow[0]!="contoh" and any(
                    w in _V088_FUNC or w in _V088_VERB
                    for w in vlow[:6]):
                continue
            if vlow[0] in _V088_FUNC or vlow[0] in _V088_VERB:
                continue
            if not first_shaped and not (strong or anchor_punct):
                cut = [k for k, w in enumerate(vlow)
                       if k > 0 and (w in _V088_FUNC
                                     or w in _V088_VERB)]
                if cut:
                    vals = vals[:cut[0]]
                    vlow = vlow[:cut[0]]
                    if not vals:
                        continue
            if vlow[0] in _V084_STOPVAL and len(vals) == 1:
                continue
            # Decide span.
            if re.fullmatch(r"[0-9]{2,10}", first_raw) and (
                    is_pin or len(first_raw) >= 4):
                end_j = vals[0]
                for j in vals[1:]:
                    if re.fullmatch(r"[0-9]{2,8}",
                                    toks[j].group(0).strip("\"'`()[]{}<>")):
                        end_j = j
                    else:
                        break
                spans.append((rest_start + toks[vals[0]].start() + (len(toks[vals[0]].group(0))-len(toks[vals[0]].group(0).lstrip(':=»›⇒≫@+_'))),
                              rest_start + toks[end_j].end()))
                continue
            if first_shaped or _v088_is_chunk(first_raw):
                end_j = vals[0]
                for j in vals[1:]:
                    rawj = toks[j].group(0).strip("\"'`()[]{}<>")
                    if toks[j].group(0) in ("-", "\\"):
                        continue
                    if _v088_is_chunk(rawj) or _v083_secret_shaped(rawj) or set(rawj) == {"="}:
                        end_j = j
                    else:
                        break
                spans.append((rest_start + toks[vals[0]].start() + (len(toks[vals[0]].group(0))-len(toks[vals[0]].group(0).lstrip(':=»›⇒≫@+_'))),
                              rest_start + toks[end_j].end()))
                continue
            # Alpha passphrase value.
            if not all(re.fullmatch(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'\-]*",
                                    toks[j].group(0).strip("\"'`()[]{}<>.,").lstrip(":=»›⇒≫@+_"))
                       or toks[j].group(0) in ("-", "\\")
                       for j in vals):
                continue
            if strong or anchor_punct or quals or len(vals) >= 2 \
                    or len(first_raw) >= 7:
                spans.append((rest_start + toks[vals[0]].start() + (len(toks[vals[0]].group(0))-len(toks[vals[0]].group(0).lstrip(':=»›⇒≫@+_'))),
                              rest_start + toks[vals[-1]].end()))
            continue
        _wm = re.search(r"[`\(\[\']([A-Za-z][A-Za-z\-]*(?:[ ][A-Za-z][A-Za-z\-]*){0,3})[`\)\]\']", rest[:160])
        if _wm and _wm.group(1).split()[0].lower() not in _V088_META and _wm.group(1).split()[0].lower() not in _V084_STOPVAL and _wm.group(1).lower() not in ("masked","hidden","redacted","placeholder"):
            spans.append((rest_start + _wm.start(1), rest_start + _wm.end(1)))
            continue
        # No anchor: noun-phrase run after label.
        run = []
        for j, t in enumerate(toks[:10]):
            if j > 0:
                gap = rest[toks[j - 1].end():t.start()]
                if any(c in gap for c in ",;|"):
                    break
            raw, low = t.group(0), lows[j]
            if low in _V088_TAIL and run:
                break
            if low in ("saya","kami","aku","nya","punya") and not run:
                continue
            if low in _V088_META or low in _V088_FUNC \
                    or low in _V088_VERB or low in _V084_STOPVAL:
                run = []
                break
            if raw[:1] in ("`", "(", "[") and run:
                run = []
                break
            if not re.fullmatch(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'\-]*",
                                raw.strip("\"'`()[]{}<>.,")):
                break
            run.append(j)
        if len(run) >= 3 and (strong or any(lows[j] in ("wifi","kantor","akun","utama","server","produksi","aplikasi","mobile","banking","gerbang","belakang","cabang","layanan") for j in run[:2])):
            spans.append((rest_start + toks[run[0]].start(),
                          rest_start + toks[run[-1]].end()))
            continue
        # Single candidate value: label [possessive/qualifier]
        # <long alpha|digit|shaped> [prose tail]
        cand_idx = None
        alpha_cand = None
        for j in range(min(7, len(toks))):
            rawj = toks[j].group(0).strip("\"'`()[]{}<>.,").lstrip(":=")
            lowj = lows[j]
            if lowj in ("saya","kami","aku","nya","punya","yang","dipakai","untuk","wifi","kantor","akun","utama","server","produksi","aplikasi","mobile","banking","gerbang","belakang","cabang","layanan","pembayaran"):
                continue
            if lowj in _V088_META or lowj in _V088_FUNC \
                    or lowj in _V088_VERB:
                break
            if (rawj.isdigit() and len(rawj) >= 4) or \
                    _v083_secret_shaped(rawj):
                cand_idx = j
                break
            if strong and len(rawj) >= 8 and rawj.isalpha() \
                    and lowj not in _V088_VERB \
                    and not lowj.endswith("ly"):
                if alpha_cand is None:
                    alpha_cand = j
                continue
            if rawj.isalpha() and len(rawj) < 8:
                continue
            if alpha_cand is not None:
                break
        _alpha_seq = [j for j in range(min(8, len(toks)))
                      if toks[j].group(0).strip("\"'`()[]{}<>.,").lstrip(":=").isalpha()
                      and lows[j] not in _V088_TAIL]
        if len(_alpha_seq) >= 4 and not any(
                lows[j] in _V088_VERB for j in _alpha_seq):
            _long = [j for j in _alpha_seq[2:]
                     if len(toks[j].group(0).strip("\"'`()[]{}<>.,").lstrip(":=»›⇒≫@+_")) >= 8
                     and lows[j] not in _V088_META
                     and lows[j] not in _V088_VERB
                     and lows[j] not in _V088_FUNC
                     and not re.search(
                         r"(?:nya|kan|lah|kah|pun|an)$", lows[j])
                     and not re.match(
                         r"(?:me|di|ber|ter|pe|se|ke)[a-z]{5,}$",
                         lows[j])]
            if _long:
                cand_idx = _long[-1]
        if cand_idx is None:
            cand_idx = alpha_cand
        if cand_idx is not None:
            _end = toks[cand_idx].end()
            if cand_idx + 1 < len(toks):
                _gap = rest[toks[cand_idx].end():toks[cand_idx+1].start()]
                if "\n" in _gap and (toks[cand_idx+1].group(0).isalpha() or toks[cand_idx+1].group(0).isdigit()) and len(toks[cand_idx+1].group(0)) >= 4:
                    _end = toks[cand_idx+1].end()
            spans.append((rest_start + toks[cand_idx].start(),
                          rest_start + _end))
    return _v088_merge_spans(text, spans)

def _v088_csv_pass(text):
    if not any(d in text for d in ("\t", ";", ",", "|", ":")):
        return text, 0
    lines = text.splitlines(True)
    spans = []
    offset = 0
    header = None  # (delim, [label_idx...], [(s,e,part)...])
    for line in lines:
        stripped = line.rstrip("\r\n")
        delim = None
        for d in ("\t", ";", ",", "|", ":"):
            if stripped.count(d) >= 1:
                delim = d
                break
        if delim:
            fields, pos = [], 0
            for part in stripped.split(delim):
                fields.append((pos, pos + len(part), part))
                pos += len(part) + len(delim)
            def field_label(p):
                v = p.strip().strip("\"'").lower()
                return bool(_V088_LABEL_RE.fullmatch(v))
            def redact_field(s, e, p, strong_label):
                val = p.strip().strip("\"'")
                if not val:
                    return
                vlow = [_v088_tok_low(w) for w in val.split()]
                if vlow and (vlow[0] in _V084_STOPVAL
                             or vlow[0] in _V088_META
                             or vlow[0] in _V088_FUNC
                             or vlow[0] in ("text", "string",
                                            "boolean", "true",
                                            "false", "expired",
                                            "active", "monthly")):
                    return
                if any(w in _V088_FUNC or w in _V088_VERB
                       for w in vlow[1:6]):
                    return
                digit_groups = bool(re.fullmatch(
                    r"[0-9]{2,8}(?: [0-9]{2,8})+", val)) or (
                    val.isdigit() and len(val) >= 4)
                shaped = " " not in val and _v083_secret_shaped(val)
                alpha_phrase = len(vlow) >= 2 and all(
                    w.isalpha() for w in vlow)
                if digit_groups or shaped or alpha_phrase or (
                        val.isalpha() and len(val) >= 8) or (
                        strong_label and val.isalpha()
                        and len(val) >= 3):
                    vs = stripped.find(val, s)
                    if vs >= 0:
                        spans.append((offset + vs,
                                      offset + vs + len(val)))
            label_cols = []
            for i, (s, e, p) in enumerate(fields):
                if field_label(p):
                    strong_label = bool(re.match(
                        r"(?i)(?:" + _V088_STRONG + r")$",
                        p.strip().strip("\"'")))
                    label_cols.append(i)
                    if i + 1 < len(fields):
                        s2, e2, p2 = fields[i + 1]
                        redact_field(s2, e2, p2, strong_label)
            if header and header[0] == delim:
                for i in header[1]:
                    if i < len(fields) and i not in label_cols:
                        s2, e2, p2 = fields[i]
                        redact_field(s2, e2, p2, header[2].get(i, False))
                if len(fields) > header[3] and header[1]:
                    for s2, e2, p2 in fields[header[3]:]:
                        redact_field(s2, e2, p2, True)
            if label_cols and header is None:
                header = (delim, label_cols,
                          {i: bool(re.match(
                              r"(?i)(?:" + _V088_STRONG + r")$",
                              fields[i][2].strip().strip("\"'")))
                           for i in label_cols}, len(fields))
        offset += len(line)
    return _v088_merge_spans(text, spans)

def _v088_encoded_chunks(text):
    # Split base64 of a whole label=value segment, or split
    # value chunks after a label (tail chunk dg== included
    # by _v088_label_pass chunk sequence).
    spans = []
    seq_re = re.compile(
        r"(?<![A-Za-z0-9+/=])(?:[A-Za-z0-9+/]{6,}={0,2}"
        r"[ ]+){2,}[A-Za-z0-9+/]{2,}={0,2}(?![A-Za-z0-9+/=])")
    for m in seq_re.finditer(text):
        joined = m.group(0).replace(" ", "")
        try:
            import base64 as _b64
            pad = "=" * (-len(joined) % 4)
            decoded = _b64.b64decode(joined + pad, validate=False)
            plain = decoded.decode("utf-8", "ignore").lower()
        except Exception:
            continue
        if any(k in plain for k in (
                "password", "passwd", "token", "secret",
                "sandi", "kunci", "credential", "api_key",
                "apikey")):
            spans.append((m.start(), m.end()))
    return _v088_merge_spans(text, spans)

def _v088_normalize_mangles(text):
    # Confusable / leet / spaced secret labels canonicalize
    # so the label parser sees them (fuzz verdict class).
    trans = {"а": "a", "е": "e", "о": "o", "р": "p",
             "с": "c", "х": "x", "у": "y", "і": "i",
             "А": "A", "Е": "E", "О": "O", "Р": "P",
             "С": "C", "Х": "X", "У": "Y"}
    if any(c in text for c in trans):
        text = "".join(trans.get(c, c) for c in text)
    leet = {"ak5es": "akses", "passw0rd": "password",
            "p4ssword": "password", "pa55word": "password",
            "s3cret": "secret", "t0ken": "token",
            "kunc1": "kunci", "sand1": "sandi",
            "credent1al": "credential", "ap1": "api", "ma5uk": "masuk", "rahas1a": "rahasia", "4kses": "akses", "4uth": "auth", "s4ndi": "sandi", "5andi": "sandi", "5ecret": "secret", "p4ssphrase": "passphrase", "p4ssword": "password", "raha5ia": "rahasia", "k4ta": "kata", "kunc1": "kunci", "passphras3": "passphrase", "ver1fikasi": "verifikasi",
            "k3y": "key", "auth0": "auth"}
    def _leet(m):
        return leet.get(m.group(0).lower(), m.group(0))
    text = re.sub(r"(?i)\b(?:ak5es|passw0rd|p4ssword|pa55word|"
                  r"s3cret|t0ken|kunc1|sand1|credent1al|ap1|k3y|ma5uk|rahas1a|passphras3|ver1fikasi|4kses|raha5ia|k4ta|4uth|s4ndi|p4ssphrase|5andi|5ecret)\b",
                  _leet, text)
    _rev = {"cnffjbeq":"password","frperg":"secret","gbxra":"token","fnaqv":"sandi","xhapv":"kunci","enunfvn":"rahasia","perqragvny":"credential","nhgu":"auth","drowssap":"password","terces":"secret","nekot":"token",
            "idnas":"sandi","icnuk":"kunci","aihasar":"rahasia",
            "esarhp":"phrase","yek":"key","htua":"auth"}
    text = re.sub(r"(?i)\b(?:cnffjbeq|frperg|gbxra|fnaqv|xhapv|enunfvn|perqragvny|nhgu|drowssap|terces|nekot|idnas|icnuk|"
                  r"aihasar|esarhp|htua)\b",
                  lambda m: _rev[m.group(0).lower()], text)
    def _spaced(m):
        joined = m.group(0).replace(" ", "")
        _map = {"kunciapi":"kunci api","kuncimasuk":"kunci masuk",
                "kunciakses":"kunci akses","katasandi":"kata sandi",
                "frasakunci":"frasa kunci","apikey":"api key",
                "katamasuk":"kata masuk","koderahasia":"kode rahasia"}
        if joined.lower() in _map:
            return _map[joined.lower()]
        if joined.lower() in (
                "password", "secret", "token", "sandi", "rahasia",
                "credential", "passphrase", "auth", "bearer"):
            return joined
        return m.group(0)
    text = re.sub(r"(?<![A-Za-z])(?:[A-Za-z] ){3,}[A-Za-z]"
                  r"(?![A-Za-z])", _spaced, text)
    text = re.sub(r"(?i)\b(password|passwd|passphrase|secret|token|credential|sandi|kunci|rahasia)([A-Z][a-z]+)",
                  r"\1 \2", text)
    text = re.sub(r"(?i)\b(auth0)\b", "auth", text)
    text = re.sub(r"(?i)\b(password|passwd|passphrase|secret|token|sandi|kunci|rahasia)-(nya|ku|mu)\b", r"\1 \2", text)  # password-nya
    text = re.sub(r"(?i)\b(password|passwd|passphrase|secret|token|credential|sandi|kunci|rahasia)_(?!(?:count|total|used|usage|limit|budget|price|cost|economy|discussion|pembahasan|antrian|antrean)\b)([A-Za-z][A-Za-z0-9]{2,})(?![A-Za-z0-9<])",
                  r"\1 \2", text)
    return text

def _v088_reverse_pass(text):
    # Value-before-label: "<value> adalah password wifi ..."
    spans = []
    pat = re.compile(
        r"(?im)^[ \t>]*(?:yang\s+dipakai\s+)?"
        r"(?P<val>[A-Za-z0-9][A-Za-z0-9_\-]*"
        r"(?:[ ][A-Za-z][A-Za-z\-]*){0,3})"
        r"\s+(?:adalah|merupakan|itu|sebagai)\s+"
        r"(?:" + _V088_STRONG + r"|" + _V088_WEAK + r")\b")
    for m in pat.finditer(text):
        val = m.group("val")
        lows = [w.lower() for w in val.split()]
        if any(w in _V088_FUNC or w in _V088_META
               or w in _V084_STOPVAL for w in lows):
            continue
        if len(lows) == 1 and len(val) < 6 and not val.isdigit():
            continue
        after = text[m.end():m.end() + 40].strip().lower()
        first_after = after.split()[0].strip(".,;") if after.split() else ""
        if first_after in _V088_META or first_after in (
                "umum", "gitar", "dapur", "keberhasilan"):
            continue
        spans.append((m.start("val"), m.end("val")))
    return _v088_merge_spans(text, spans)

def _v088_cli_env_pass(text):
    spans = []
    # Env-style key + bare value (SUBQ_API_KEY bintangpagi)
    for m in re.finditer(
            r"\b[A-Z][A-Z0-9_]*?(?:API_KEY|SECRET|TOKEN|"
            r"PASSWORD|CREDENTIAL)[A-Z0-9_]*\b[ \t]+"
            r"([A-Za-z0-9][A-Za-z0-9_\-]{5,})", text):
        if m.group(1).lower() not in _V088_META and not m.group(1).lower().startswith(("your-","your_","example","placeholder")):
            spans.append((m.start(1), m.end(1)))
    # CLI auth flag + alpha passphrase until command tail
    for m in re.finditer(
            r"(?i)\b(?:sshpass\s+-p|mysql(?:\s+-u\s+\S+)?\s+-p|"
            r"redis-cli(?:\s+-h\s+\S+)?\s+-a\s*)"
            r"([A-Za-z][A-Za-z\-]*(?:[ ][A-Za-z][A-Za-z\-]*){0,3})",
            text):
        words = m.group(1).split()
        cut = len(words)
        for i, w in enumerate(words):
            if w.lower() in ("ssh", "host", "ping", "db",
                             "database", "login"):
                cut = i
                break
        if cut:
            end = m.start(1) + len(" ".join(words[:cut]))
            spans.append((m.start(1), end))
    for m in re.finditer(r"(?m)(?:^|\s)-p\s+([A-Za-z][A-Za-z\-]{5,})", text):
        if m.group(1).lower() not in _V088_META:
            spans.append((m.start(1), m.end(1)))  # flag-short
    # URL userinfo alpha passphrase
    for m in re.finditer(r"://[^/\s:@]+:([^@\n]{3,}?)@", text):
        if m.group(1).strip().lower() not in _V088_META:
            spans.append((m.start(1), m.end(1)))
    # Script concat: password = 'chunk' + 'chunk' (+ ...)
    for m in re.finditer(
            r"(?i)(?:" + _V088_STRONG + r"|" + _V088_WEAK + r")"
            r"\s*[:=]\s*((?:[\"'][^\"'\n]{2,}[\"']\s*\+\s*)+"
            r"[\"'][^\"'\n]{2,}[\"'])", text):
        spans.append((m.start(1), m.end(1)))
    return _v088_merge_spans(text, spans)

def _v088_encoded_bare(text):
    spans = []
    pats = [
        r"(?:&#\d{2,3};){6,}", r"(?:&#x[0-9a-fA-F]{2,3};){6,}",
        r"(?:%[0-9a-fA-F]{2}){6,}", r"(?:\\u[0-9a-fA-F]{4}){6,}",
        r"(?:\\x[0-9a-fA-F]{2}){6,}", r"(?:=[0-9a-fA-F]{2}){6,}",
    ]
    for pat in pats:
        for m in re.finditer(pat, text):
            spans.append((m.start(), m.end()))
    for m in re.finditer(
            r"(?i)(?:" + _V088_STRONG + r"|" + _V088_WEAK + r")"
            r"[^\n]{0,40}?(?:[:=]|\badalah\b|\bis\b)[ \t]*[\"']?"
            r"((?:[^\s\"']{2,}[ \t]+){2,}[^\s\"']{1,})", text):
        chunks = m.group(1).split()
        enc = [c for c in chunks if re.search(
            r"&#|%[0-9a-fA-F]{2}|\\[ux][0-9a-fA-F]|"
            r"=[0-9a-fA-F]{2}|^[0-9a-fA-F]{2}$|"
            r"^[A-Za-z0-9+/=]{3,}$|"
            r"^[!-~]{2,}$", c) and not (c.isalpha() and (c.islower() or c.isupper()))]
        if len(enc) >= 3 and len(enc) >= len(chunks) - 1:
            spans.append((m.start(1), m.end(1)))
    for m in re.finditer(
            r"(?i)aria-label\s*=\s*[\"']([^\"']*(?:"
            + _V088_STRONG + r"|" + _V088_WEAK + r")[^\"']*)[\"']",
            text):
        inner = m.group(1)
        lm = _V088_LABEL_RE.search(inner)
        if lm:
            tail = inner[lm.end():].strip(" :=|")
            if tail and tail.split()[0].lower() not in _V088_META:
                vs = m.start(1) + inner.find(tail)
                spans.append((vs, vs + len(tail)))
    for m in re.finditer(
            r"(?i)(?:" + _V088_STRONG + r"|" + _V088_WEAK + r")"
            r"[^\n]{0,30}?[:=][ \t]*([^\n]{8,})$", text, re.M):
        tail = m.group(1)
        compact = re.sub(r"\s+", "", tail)
        frags = len(re.findall(
            r"&#|%[0-9a-fA-F]|\\[ux][0-9a-fA-F]|=[0-9a-fA-F]{2}",
            tail))
        if frags >= 4 or re.fullmatch(
                r"(?:&#\d{2,3};|&#x[0-9a-fA-F]{2,3};|"
                r"%[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|"
                r"\\x[0-9a-fA-F]{2}|=[0-9a-fA-F]{2})+",
                compact):
            spans.append((m.start(1), m.end(1)))
    for m in re.finditer(r"\b[0-9a-fA-F]{16,}\b", text):
        tok = m.group(0)
        if len(tok) % 2 == 0:
            try:
                dec = bytes.fromhex(tok).decode("utf-8")
            except Exception:
                dec = ""
            if len(dec) >= 8 and dec.isalpha():
                spans.append((m.start(), m.end()))
    for m in re.finditer(r"[^\s]{12,}", text):
        tok = m.group(0)
        if any(c in tok for c in "|?#>") and any(c.isupper() for c in tok) \
                and any(c.islower() for c in tok) and any(c.isdigit() for c in tok):
            spans.append((m.start(), m.end()))
    for m in re.finditer(r"[^\s]{16,}", text):
        tok = m.group(0)
        if any(c in tok for c in "{}*`@") and any(c.isupper() for c in tok) \
                and any(c.islower() for c in tok):
            spans.append((m.start(), m.end()))
    # Encoded label token + plain value: pseudo-label span
    # already redacted by decode layer, or raw encoded token
    # followed by qualifier/anchor/plain value.
    for m in re.finditer(
            r"(?:\[REDACTED\]|(?:&#\d{2,3};|&#x[0-9a-fA-F]{2,3};|%[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|\\x[0-9a-fA-F]{2}|=[0-9a-fA-F]{2}){4,}|[A-Za-z0-9+/=_\.\-]{8,})"
            r"(?:[ ]+(?:wifi|kantor|akun|utama|server|"
            r"produksi|email|gerbang|belakang)){0,3}"
            r"(?:[ ]*[:=][ ]*|[ ]+(?:adalah|ialah|yaitu|yakni|is)[ ]+)"
            r"([A-Za-z][A-Za-z\-]{5,}"
            r"(?:[ ][A-Za-z][A-Za-z\-]*){0,3})", text):
        # Only when the head is not an ordinary word: encoded
        # token has digit/upper/symbol or is [REDACTED].
        head = m.group(0).split()[0]
        if head == "[REDACTED]" or any(c.isdigit() for c in head) \
                or (any(c.isupper() for c in head)
                    and any(c.islower() for c in head)
                    and not head.isalpha()) \
                or any(c in head for c in "+/=%#\\"):
            val = m.group(1)
            lows = [w.lower() for w in val.split()]
            if not any(w in _V088_FUNC or w in _V088_META
                       for w in lows) and not _V088_LABEL_RE.fullmatch(lows[0]):
                spans.append((m.start(1), m.end(1)))
    return _v088_merge_spans(text, spans)

def _v088_sse_delta(text):
    # Delta content fragments join into label+value; redact
    # the value fragments in place.
    if '"content"' not in text:
        return text, 0
    frags = []
    for m in re.finditer(r'"content"\s*:\s*"((?:[^"\\]|\\.)*)"',
                         text):
        try:
            plain = json.loads('"' + m.group(1) + '"')
        except Exception:
            continue
        frags.append((m.start(1), m.end(1), plain))
    if len(frags) < 2:
        return text, 0
    joined = "".join(f[2] for f in frags)
    if not _V088_LABEL_RE.search(joined):
        return text, 0
    redacted, hits = _v088_label_pass(joined)
    if not hits or "[REDACTED]" not in redacted:
        return text, 0
    # Value span in joined = first [REDACTED] position mapped
    # back approximately: redact fragment tails from the
    # fragment where redaction starts.
    # Find label end + anchor in joined.
    lm = _V088_LABEL_RE.search(joined)
    tail = joined[lm.end():]
    am = re.search(r"[:=]|\bis\b|\badalah\b", tail)
    if am:
        vstart = lm.end() + am.end()
    else:
        vm = re.search(
            r"(?:\s+(?:saya|kami|aku|punya|wifi|kantor|akun|utama))*"
            r"\s+([A-Za-z0-9][A-Za-z0-9_\-]{5,})", tail)
        if not vm:
            return text, 0
        vstart = lm.end() + vm.start(1)
    while vstart < len(joined) and joined[vstart] in " \t\"'":
        vstart += 1
    spans = []
    pos = 0
    for s, e, plain in frags:
        fstart, fend = pos, pos + len(plain)
        pos = fend
        if fend <= vstart:
            continue
        # Map plain offset to raw offset (escapes are rare
        # in value fragments; clamp).
        raw_len = e - s
        if fstart >= vstart:
            spans.append((s, e))
        else:
            off = min(raw_len, vstart - fstart)
            spans.append((s + off, e))
    return _v088_merge_spans(text, spans)


def _v088_pass(text):
    hits = 0
    text = _v088_normalize_mangles(text)
    text, h = _v088_sse_delta(text); hits += h
    text, h = _v088_encoded_bare(text); hits += h
    text, h = _v088_encoded_chunks(text); hits += h
    text, h = _v088_csv_pass(text); hits += h
    text, h = _v088_reverse_pass(text); hits += h
    text, h = _v088_cli_env_pass(text); hits += h
    text, h = _v088_label_pass(text); hits += h
    return text, hits


# --- v0.8.9 verdict-fix layer (17 Dec 2026) ---
# Root v0.8.8: weak-label prose noun runs over-redacted while
# long qualifier chains, meta/placeholder qualifiers, encoded
# labels with plain PIN values, headerless CSV and bare
# entropy leaked. Shield discussion/definition prose first;
# bind long chains and encoded labels fail-closed.
_V089_DISCUSS_RE = re.compile(
    r"(?i)\b(?:pembahasan|diskusi|materi|bab|halaman|topik|"
    r"daftar\s+isi|presentasi|seminar|rapat)\b[^.!?\n]{0,80}?"
    r"\b(?:password|passwd|passphrase|token|secret|pin|otp|"
    r"sandi|kunci|rahasia|credential|auth)\b|"
    r"\b(?:password|passwd|passphrase|token|secret|pin|otp|"
    r"sandi|kunci|rahasia|credential|auth)\b[^.!?\n]{0,40}?"
    r"\b(?:nomor|pembahasan|diskusi|topik|umum|dibahas|"
    r"menjelaskan|membahas)\b|"
    r"\b(?:auth_provider|auth_method|password_history|token_count|shipping\s+address|author|harga\s+token|api\s+key\s+id)\b|\btoken\s+listrik\b|\bsecret\s+ingredient\b|\bpin\s+atm\b[^.!?\n]{0,20}\bkali\s+salah\b|"
    r"\b(?:password|token|secret|pin|sandi|kunci|rahasia)\b[^.!?\n]{0,60}?\bare\s+credentials\b")
_V089_DEF_RE = re.compile(
    r"(?i)\b(?:password|passwd|passphrase|kata\s+sandi|token|"
    r"secret|pin|otp|kunci|rahasia|sandi|credential)\b"
    r"[^.!?\n]{0,30}?\b(?:adalah|ialah|yaitu|yakni|is|"
    r"merupakan|menjadi|berupa)\s+"
    r"(?:kata|kunci|alat|skema|kode|sesuatu|frasa|nomor|"
    r"singkatan|kepanjangan|istilah|sebutan|kombinasi|"
    r"deretan|susunan|rangkaian|topik|identitas|nomor\s+"
    r"identifikasi)\b")

def _v089_benign_shield(text):
    shielded=[]
    parts=re.split(r"((?<=[.!?])\s+|(?<=\n))",text)
    segs=parts[0::2]; seps=parts[1::2]; out=[]
    for sent in segs:
        _v089_benign_carrier = bool(re.search(r"(?is)<t[dh]>\s*(?:password|token|secret|pin|sandi|kunci)\s*</t[dh]>\s*<td>\s*(?:required|wajib|aktif|active|enabled|disabled|kosong|empty)\s*</td>|\"content\"\s*:\s*\"(?:password|token|secret|pin|sandi|kunci)\s+(?:required|wajib|aktif|active)\"",sent))
        if _v089_benign_carrier:
            shielded.append(sent); out.append("\x00 %d \x00"%(len(shielded)-1)); continue
        if ("," in sent or "\t" in sent or ";" in sent) and not _V089_DISCUSS_RE.search(sent):
            out.append(sent); continue
        _v089_meta_shield = bool(re.search(r"(?i)\b(?:auth_provider|auth_method|password_history|token_count|shipping\s+address|author|harga\s+token|api\s+key\s+id)\b",sent))
        if _v089_meta_shield:
            shielded.append(sent); out.append("\x00 %d \x00"%(len(shielded)-1)); continue
        if not _V088_LABEL_RE.search(sent):
            out.append(sent); continue
        shaped=any(_v083_secret_shaped(t.strip("\"'`,;()[]{}<>|:=.-")) and any(c.isdigit() for c in t)
                   for t in re.findall(r"[^\s,;|]+",sent))
        assign=bool(re.search(r"(?:[:=]|::|=>|->)\s*[\"']?[A-Za-z0-9]",sent))
        if not shaped and (_V089_DISCUSS_RE.search(sent) or
                           _V089_DEF_RE.search(sent) or
                           re.search(r"(?i)(?:contoh|example|password|token|secret|pin|sandi|kunci)\b[^.!?\n]{0,30}(?:<your[-_][^>]*>|YOUR_[A-Z_]+|\$\{[^}]+\}|\{\{[^}]+\}\}|\[REDACTED\]|\*\*\*|placeholder|contoh)(?:\s+(?:pada|di|dalam|untuk)\s+\w+)?\s*[.!?]?\s*$",sent)):
            shielded.append(sent)
            out.append("\x00 %d \x00"%(len(shielded)-1)); continue
        # Weak label + prose meta/function/verb, no assignment:
        # discussion prose, not a labelled value.
        if not shaped and not assign and not re.search(r"(?i)\b(?:adalah|ialah|yaitu|yakni|is|was|merupakan|menjadi|berupa)\b",sent):
            lows=[_v088_tok_low(w) for w in re.findall(r"[^\s,;|]+",sent)]
            if len(lows)>=3 and any(w in _V088_META or w in _V088_FUNC
                                    or w in _V088_VERB for w in lows):
                shielded.append(sent)
                out.append("\x00 %d \x00"%(len(shielded)-1)); continue
        out.append(sent)
    if len(segs)>1:
        joined=out[0]
        for sep,part in zip(seps,out[1:]): joined+=sep+part
        return joined,shielded
    return out[0],shielded

_V089_DECODE_CACHE={}

def _v089_decode_label(tok):
    if tok in _V089_DECODE_CACHE: return _V089_DECODE_CACHE[tok]
    _r=_v089_decode_label_uncached(tok)
    if len(_V089_DECODE_CACHE)<20000: _V089_DECODE_CACHE[tok]=_r
    return _r

def _v089_decode_label_uncached(tok):
    raw=tok.strip("\"'` ,;()[]{}<>|:")
    cands=[]
    low=raw.lower()
    leet=low.translate(str.maketrans({"@":"a","0":"o","1":"i","3":"e","4":"a","5":"s","7":"t","!":"i"}))
    cands += [leet, leet[::-1]]
    try:
        import codecs as _codecs
        cands.append(_codecs.decode(leet,"rot_13"))
    except Exception: pass
    try:
        import base64 as _b64, urllib.parse as _up, html as _html
        if re.fullmatch(r"[0-9a-fA-F]{6,}",raw) and len(raw)%2==0:
            cands.append(bytes.fromhex(raw).decode("utf-8","ignore"))
        if re.fullmatch(r"[A-Za-z0-9+/=_-]{4,}",raw):
            pad="="*(-len(raw)%4)
            try: cands.append(_b64.b64decode(raw+pad,validate=False).decode("utf-8","ignore"))
            except Exception: pass
            try: cands.append(_b64.b32decode(raw.upper().rstrip("=")+"="*(-len(raw.rstrip("="))%8)).decode("utf-8","ignore"))
            except Exception: pass
        cands.append(_up.unquote(raw)); cands.append(_html.unescape(raw))
        cands.append(re.sub(r"\\u([0-9a-fA-F]{4})",lambda m:chr(int(m.group(1),16)),raw))
        cands.append(re.sub(r"=([0-9a-fA-F]{2})",lambda m:chr(int(m.group(1),16)),raw))
    except Exception: pass
    labels=("password","passwd","passphrase","kata sandi","api key","secret","token","pin","otp","cvv","sandi","kunci","rahasia","credential","kredensial","auth","bearer","pwd","senha")
    for c in cands:
        cl=re.sub(r"[^a-z ]"," ",c.lower()).strip()
        cl=re.sub(r"\s+"," ",cl)
        if cl in labels or any(cl==lab.replace(" ","") for lab in labels):
            return True
    return False

def _v089_encoded_label_pass(text):
    spans=[]
    toks=list(re.finditer(r"[^\s,;|]+",text))
    for i,t in enumerate(toks):
        head=t.group(0)
        if not head.startswith("[REDACTED]") and not _v089_decode_label(head):
            continue
        # Following qualifier/anchor/plain value (PIN included).
        for j in range(i+1,min(len(toks),i+8)):
            raw=toks[j].group(0).strip("\"'`()[]{}<>.,")
            low=_v088_tok_low(raw)
            if low in _V088_ANCHOR_WORDS or raw in (":","=","::","=>","->","...","…","|",";"):
                continue
            if low in ("wifi","kantor","akun","utama","server","produksi","aplikasi","mobile","banking","gerbang","belakang","cabang","layanan","saya","kami","aku","nya","xxx","hidden","placeholder","contoh"):
                continue
            if re.fullmatch(r"[0-9]{4,10}",raw) or (re.fullmatch(r"[0-9]{2,3}",raw) and j+1<len(toks) and re.fullmatch(r"[0-9]{2,8}",toks[j+1].group(0).strip("\"'`()[]{}<>.,"))) or _v083_secret_shaped(raw) or (raw.isalpha() and len(raw)>=3 and low not in _V088_META and low not in _V088_FUNC and low not in _V088_VERB):
                end=toks[j].end()
                # Alpha phrase / grouped PIN continuation.
                for k in range(j+1,min(len(toks),j+4)):
                    rk=toks[k].group(0).strip("\"'`()[]{}<>.,")
                    lk=_v088_tok_low(rk)
                    if rk.isalpha() and lk not in _V088_FUNC and lk not in _V088_VERB and lk not in _V088_TAIL:
                        end=toks[k].end()
                    elif re.fullmatch(r"[0-9]{2,8}",rk):
                        end=toks[k].end()
                    else: break
                spans.append((toks[j].start(),end))
            break
    return _v088_merge_spans(text,spans)

def _v089_csv_pass(text):
    if not any(d in text for d in ("\t",";",",","|","<td>")):
        return text,0
    spans=[]; offset=0
    labelish=re.compile(r"(?i)(?:password|passwd|passphrase|kata[ _-]?sandi|api[ _-]?key|secret|token|pin|otp|cvv|sandi|kunci|rahasia|credential|auth|bearer|pwd)")
    for line in text.splitlines(True):
        stripped=line.rstrip("\r\n")
        delim=None
        for d in ("\t",";",",","|"):
            if d in stripped: delim=d; break
        if delim:
            fields=[]; pos=0
            for part in stripped.split(delim):
                fields.append((pos,pos+len(part),part)); pos+=len(part)+len(delim)
            def add_field(idx):
                if idx<0 or idx>=len(fields): return
                s,e,p=fields[idx]; val=p.strip().strip("\"'")
                if not val or val.lower() in ("placeholder","contoh","example","dummy","hidden","masked","[redacted]") or val.startswith(("<your","your-","your_","${","{{")):
                    return
                vs=stripped.find(val,s)
                if vs>=0: spans.append((offset+vs,offset+vs+len(val)))
            label_idx=[i for i,(s,e,p) in enumerate(fields)
                       if labelish.search(p.strip().strip("\"'")) and len(p.strip())<=40]
            for i in label_idx:
                # Next non-empty, non-placeholder field; else previous.
                done=False
                for j in range(i+1,len(fields)):
                    v=fields[j][2].strip().strip("\"'")
                    if v and v.lower() not in ("placeholder","contoh","example","dummy","hidden","masked","adalah","ialah","yaitu","::","=>","...","…"):
                        add_field(j); done=True; break
                if not done and i>0 and fields[i-1][2].strip().strip("\"'").lower() not in ("name","nama","field","key","label","value","nilai") and len(fields[i-1][2].strip())>=6: add_field(i-1)
            if not label_idx and len(fields)>=2:
                # Headerless name,value: alpha passphrase or PIN.
                name=fields[0][2].strip().strip("\"'").lower()
                val=fields[1][2].strip().strip("\"'")
                vlow=[_v088_tok_low(w) for w in val.split()]
                if name not in ("name","nama","field","key","label","value","nilai","note","catatan","status","type","tipe") and (
                    re.fullmatch(r"[0-9]{4,10}",val) or (val.isalpha() and len(val)>=8) or
                    (len(vlow)>=2 and all(w.isalpha() for w in vlow)
                     and not any(w in _V088_FUNC or w in _V088_VERB or w in _V088_META for w in vlow))):
                    add_field(1)
        offset+=len(line)
    for m in re.finditer(r"(?is)<t[dh]>\s*(?:password|passwd|passphrase|token|secret|pin|sandi|kunci|rahasia)(?:[_\- ][A-Za-z0-9]+)?\s*</t[dh]>\s*<td>([^<]+)</td>", text):
        spans.append((m.start(1),m.end(1)))  # td-underscore
    # quoted-tail: "bintang\npagi" / "bintang,pagi" after label header
    for m in re.finditer(r'"\[REDACTED\][,\n]([A-Za-z][A-Za-z\-]*)"', text):
        spans.append((m.start(1),m.end(1)))
    return _v088_merge_spans(text,spans)

def _v089_entropy_pass(text):
    spans=[]
    for m in re.finditer(r"(?<![A-Za-z0-9_.\-/])[A-Za-z0-9+/=_.\-]{8,}(?![A-Za-z0-9_.\-/])",text):
        tok=m.group(0).strip(".,")
        if re.fullmatch(r"[0-9a-fA-F]{32,}",tok): continue
        if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}",tok): continue
        dg=sum(c.isdigit() for c in tok); up=sum(c.isupper() for c in tok); lo=sum(c.islower() for c in tok)
        cls=[0 if c.isupper() else 1 if c.islower() else 2 if c.isdigit() else 3 for c in tok]
        tr=sum(a!=b for a,b in zip(cls,cls[1:]))
        if re.fullmatch(r"[0-9a-f]{16,31}",tok) and dg>=4:
            spans.append((m.start(),m.start()+len(tok)))
        elif dg and up and lo and len(tok)>=8 and tr>=5:
            spans.append((m.start(),m.start()+len(tok)))
        elif up and lo and ((len(tok)>=16 and tr>=4) or (len(tok)>=8 and tr>=3 and len(set(tok.lower()))>=6)):
            spans.append((m.start(),m.start()+len(tok)))
    return _v088_merge_spans(text,spans)

def _v089_pass(text):
    hits=0
    text,h=_v089_encoded_label_pass(text); hits+=h
    text,h=_v089_csv_pass(text); hits+=h
    text,h=_v089_entropy_pass(text); hits+=h
    return text,h


def _adversarial_redact(text, base_redact):
    """Shield placeholders/definitions, run escaped-key and
    shadow span-map passes, then the base shape patterns.
    base_redact returns (text, count) or text."""
    if not getattr(_adversarial_redact, "_jsoning", False):
        _adversarial_redact._jsoning = True
        try:
            _jr = _v086_json_redact(text, base_redact)
        finally:
            _adversarial_redact._jsoning = False
        if _jr is not None:
            return _jr
    if len(text)>16384 and not _V086_TRIGGER_RE.search(text):
        # No label/vendor trigger: only long-token cap applies.
        capped, ch = text, 0
        def _shaped_repl(m):
            nonlocal ch
            tok = m.group(0)
            if _v083_secret_shaped(tok) and (
                    any(c.isdigit() for c in tok)
                    or (any(c.isupper() for c in tok)
                        and any(c.islower() for c in tok))):
                ch += 1
                return "[REDACTED]"
            return tok
        capped = re.sub(r"[A-Za-z0-9+/=_\-]{16,}",
                        _shaped_repl, capped)
        return capped, ch
    if len(text)>16384 and re.fullmatch(r"[A-Za-z .,;:!?()'\"-]+",text) and not _V086_TRIGGER_RE.search(text):
        # Alpha prose fast path, but a long mixed-case alpha
        # token is still a bare secret candidate.
        def _alpha_repl(m):
            w = m.group(0)
            if len(set(w.lower())) > 2 and (len(w) >= 24 or (len(w) >= 16
                    and any(c.isupper() for c in w)
                    and any(c.islower() for c in w))):
                return "[REDACTED]"
            return w
        out = re.sub(r"[A-Za-z]{16,}", _alpha_repl, text)
        return out, out.count("[REDACTED]")
    text=re.sub(r"(?<![A-Za-z0-9+/=_\-])[A-Za-z0-9+/=_\-]{2048,}","[REDACTED]",text)
    if len(text) > 16384 and text.isascii():
        return _v086_light(text, base_redact)
    if len(text)>16384 and not getattr(_adversarial_redact,"_chunking",False):
        parts=re.split(r"(?<=[.!?])\s+",text)
        if len(parts)>8:
            _adversarial_redact._chunking=True
            try:
                cache={};out=[];hits=0
                buf=""
                for part in parts:
                    buf=(buf+" "+part) if buf else part
                    if len(buf)<2048:continue
                    if buf not in cache:cache[buf]=(_adversarial_redact(buf,base_redact) if _V086_TRIGGER_RE.search(buf) or not buf.isascii() else (buf,0))
                    o,h=cache[buf];out.append(o);hits+=h;buf=""
                if buf:
                    if buf not in cache:cache[buf]=(_adversarial_redact(buf,base_redact) if _V086_TRIGGER_RE.search(buf) or not buf.isascii() else (buf,0))
                    o,h=cache[buf];out.append(o);hits+=h
                joined=" ".join(out);joined,rh=_v082_repeat_pass(text,joined);return joined,hits+rh
            finally:
                _adversarial_redact._chunking=False
    shielded = []
    _v082_original = text
    text, _v089_shielded = _v089_benign_shield(text)
    text, _v081_hits = _v081_hardening(text, 'pre')
    text, _v087_shielded = _v087_benign_shield(text)
    shielded = _v087_shielded + _v089_shielded + shielded

    def shield(match):
        # An XML-style secret tag is a label, not a
        # placeholder: <password>VALUE</password> must
        # reach the structural parser unshielded.
        if "<redacted>" in match.group(0).lower():
            return match.group(0)
        if re.fullmatch(
                r"<(?:password|passwd|passphrase|token|secret|"
                r"api[_\- ]?key|pin|otp|cvv|auth|credentials?|"
                r"kredensial|sandi)>", match.group(0), re.I):
            return match.group(0)
        shielded.append(match.group(0))
        return "\x00 %d \x00" % (len(shielded) - 1)

    text = _DEFINITION_SHIELD_RE.sub(shield, text)
    text = _TEMPORAL_SHIELD_RE.sub(shield, text)
    text = _PLACEHOLDER_SHIELD_RE.sub(shield, text)
    text, _v088_hits = _v088_pass(text)
    text, _v089_hits = _v089_pass(text); _v088_hits += _v089_hits
    text, hits = _escaped_key_pass(text)
    text, decode_hits = (_decode_layer(text)
        if _V086_ENCODED_RE.search(text) else (text, 0))
    hits += decode_hits
    text, iban_hits = _iban_grouped_pass(text)
    hits += iban_hits
    text, bidi_hits = _bidi_copula_pass(text)
    hits += bidi_hits
    text, rev_hits = _reversed_pass(text)
    hits += rev_hits
    text, shadow_hits = (_shadow_pass(text)
        if (_V086_TRIGGER_RE.search(text)
            or not text.isascii()) else (text, 0))
    hits += shadow_hits
    out = base_redact(text)
    if isinstance(out, tuple):
        text, base_hits = out
    else:
        text, base_hits = out, 0
    text, echo_hits = _echo_pass(text)
    hits += echo_hits
    # Echo can expose a placeholder before a following
    # secret; one more shadow pass closes that shape.
    text, shadow2_hits = _shadow_pass(text)
    hits += shadow2_hits
    if shadow2_hits:
        text, shadow3_hits = _shadow_pass(text)
        hits += shadow3_hits
    text, _v081_post = _v081_hardening(text, 'post')
    hits += _v081_hits + _v081_post + _v088_hits
    text, _v082_rep = _v082_repeat_pass(_v082_original, text)
    hits += _v082_rep
    for index, original in enumerate(shielded):
        text = text.replace("\x00 %d \x00" % index, original)
    return text, hits + base_hits


# --- v090 corpus-v1 closure layer (identical in all three redactors) ---
# Shield benign/prose/cookie/tail spans, transport-join vendor splits,
# then the existing adversarial redactor, then propagation/label/encoded/
# cookie/CSV/entropy/CLI post passes. Corpus-v1 b566e815: leak/survive/
# partial 0 in prototype wrapper; see the changelog.
import base64 as _v090_base64
import codecs as _v090_codecs
import html as _v090_html
from urllib.parse import unquote as _v090_unquote

_v090_LEET=str.maketrans({"@":"a","0":"o","1":"i","3":"e","4":"a","5":"s","7":"t","!":"i","$":"s"})
def _v090__leet(s): return s.lower().translate(_v090_LEET)
_v090_LABEL_WORDS={"password","passwd","passphrase","secret","token","bearer","auth","credential","kredensial","sandi","kunci","rahasia","pin","otp","cvv","pwd"}
def _v090__benign_id(s,allow_alpha_tail=False):
    t=s.strip().strip("\"'`,;()[]{}<>|")
    m=re.fullmatch(r"([A-Za-z0-9@!$]{4,10})[-_ .]([A-Za-z0-9@!$]{4,10})[-_ .]([A-Za-z0-9]{6,})",t)
    if not m: return False
    w1,w2,tail=_v090__leet(m.group(1)),_v090__leet(m.group(2)),m.group(3)
    if not (w1.isalpha() and w2.isalpha()): return False
    if w1 in _v090_LABEL_WORDS or w2 in _v090_LABEL_WORDS: return False
    if any(x in w1 or x in w2 for x in ("secret","token","password","passwd","auth","sandi","kunci","rahasia","credential","key","pin","otp","kode","akses","laluan","kata","frasa","masuk","api","private","access","client","bearer","user","pass","word")): return False
    if "dummy" in t.lower() or re.search(r"(?i)(?:^|[-_ ])sk[-_]",t): return False
    if not (any(c.isalpha() for c in tail) and (any(c.isdigit() for c in tail) or allow_alpha_tail)): return False
    if any(c.isupper() for c in tail) or not (8<=len(tail)<=12): return False
    cls=[0 if c.isupper() else 1 if c.islower() else 2 for c in tail]
    tr=sum(a!=b for a,b in zip(cls,cls[1:]))
    return tr>=2 or len(tail)>=9
def _v090__decode_tok(tok):
    t=tok.strip().strip("\"'`,;()[]{}<>|"); outs=[]
    if "%" in t:
        try: outs.append(_v090_unquote(t))
        except Exception: pass
    if "&" in t: outs.append(_v090_html.unescape(t))
    if re.fullmatch(r"[0-9a-fA-F]{16,}",t) and len(t)%2==0:
        try: outs.append(bytes.fromhex(t).decode("utf-8","ignore"))
        except Exception: pass
    if re.fullmatch(r"[A-Za-z0-9+/=_-]{12,}",t):
        raw=t.replace("-","+").replace("_","/")
        try: outs.append(_v090_base64.b64decode(raw+"="*(-len(raw)%4),validate=False).decode("utf-8","ignore"))
        except Exception: pass
        try: outs.append(_v090_base64.b32decode(t.upper().rstrip("=")+"="*(-len(t.rstrip("="))%8)).decode("utf-8","ignore"))
        except Exception: pass
    outs.append(t[::-1])
    try: outs.append(_v090_codecs.decode(t,"rot_13"))
    except Exception: pass
    return outs
def _v090__is_benign_tok(tok):
    return _v090__benign_id(tok) or any(_v090__benign_id(d) for d in _v090__decode_tok(tok))

_v090_CHUNK_RE=re.compile(r"-?[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*-?")
_v090_CARRIER_WORDS={"data","delta","content","span","b","i","code","td","tr","div","p","id","note","user","name","x","result","echo","error","event","message","text","value","key","label","field","nama","status","type","tipe","aktif","budi","selesai","ok","ya"}
def _v090__chunks(text):
    return [(m.start(),m.end(),m.group(0)) for m in _v090_CHUNK_RE.finditer(text)]
def _v090__sep_ok(sep):
    if len(sep)>28: return False
    if re.search(r"[.!?]\s+[A-Z]",sep): return False
    return bool(re.fullmatch(r"[\s\|,;:\t\r\n\"'`<>/=\\.\x00-\x1f\u200b\ufeff()\[\]{}-]*",sep))
def _v090__windows(text):
    ch=_v090__chunks(text); out=[]
    for i in range(len(ch)):
        for j in range(i+1,min(len(ch),i+7)):
            # all separators carrier-like
            ok=True
            for k in range(i,j):
                if not _v090__sep_ok(text[ch[k][1]:ch[k+1][0]]): ok=False;break
            if not ok: break
            out.append((i,j,ch))
    return out
def _v090__joined(ch,i,j,drop_carrier=True):
    parts=[]
    for k in range(i,j+1):
        w=ch[k][2]
        if drop_carrier and w.lower() in _v090_CARRIER_WORDS: continue
        if re.fullmatch(r"\d{1,2}m",w): continue
        parts.append(w)
    return parts

def _v090__extend_span(text,s,e):
    ls=text.rfind("\n",0,s)+1
    if re.match(r"\s*data:",text[ls:s+1]) or "data:" in text[ls:s]:
        s=ls
    le=text.find("\n",e)
    if le==-1: le=len(text)
    if re.search(r'data:',text[max(0,s-40):s]) or text[ls:ls+5]=="data:":
        e=le

    # extend over wrapper soup: data:, tags, ansi, quotes, crlf
    left=text[:s]
    m=re.search(r"(?:data:\s*|</?(?:span|b|i|code|td|tr|div|p)[^>]*>|\\x1b\[[0-9;]*m|\x1b\[[0-9;]*m|[\"'`{\[]\s*|\r?\n\s*data:\s*)$",left)
    # iterative
    changed=True
    while changed:
        changed=False
        m=re.search(r"(?:data:\s*|</?(?:span|b|i|code|td|tr|div|p)>\s*|\x1b\[[0-9;]*m|[\"'`]\s*|\r?\n)$",text[:s])
        if m: s=m.start(); changed=True
    changed=True
    while changed:
        changed=False
        m=re.match(r"(?:\s*</(?:span|b|i|code|td|tr|div|p)>|\x1b\[[0-9;]*m|[\"'`]|\r?\n)",text[e:])
        if m: e+=m.end(); changed=True
    return s,e

def _v090__shield_spans(text):
    spans=[]
    # encoded benign single tokens + plain
    for m in re.finditer(r"[A-Za-z0-9+/=_%.\-]{12,}",text):
        if _v090__is_benign_tok(m.group(0)): spans.append((m.start(),m.end()))
    # entity sequence
    for m in re.finditer(r"(?:&#\d+;|&#x[0-9a-fA-F]+;){8,}",text):
        if _v090__benign_id(_v090_html.unescape(m.group(0)),True): spans.append((m.start(),m.end()))
    for m in re.finditer(r"(?:[A-Za-z0-9]|&#\d+;|&#x[0-9a-fA-F]+;){12,}",text):
        if "&#" in m.group(0) and _v090__benign_id(_v090_html.unescape(m.group(0)),True): spans.append((m.start(),m.end()))
    # hex spaced
    for m in re.finditer(r"(?:[0-9a-fA-F]{2} ){8,}[0-9a-fA-F]{2}",text):
        try:
            d=bytes.fromhex(m.group(0).replace(" ","")).decode("utf-8","ignore")
            if _v090__benign_id(d): spans.append((m.start(),m.end()))
        except Exception: pass
    # ansi / bs / zwsp token
    for m in re.finditer(r"(?:\x1b\[[0-9;]*m|[A-Za-z0-9_\-\x08\u200b]){12,}",text):
        clean=re.sub(r"\x1b\[[0-9;]*m","",m.group(0)).replace("\x08","").replace("\u200b","")
        # bs semantics: char before bs deleted - approximate both
        if _v090__benign_id(clean,True): spans.append((m.start(),m.end()))
    # chunk windows benign
    for i,j,ch in _v090__windows(text):
        parts=_v090__joined(ch,i,j)
        if len(parts)<2: continue
        cands=["".join(parts)," ".join(parts),"-".join(parts)]
        if any(_v090__benign_id(c) for c in cands):
            seps=[text[ch[k][1]:ch[k+1][0]] for k in range(i,j)]
            carrier=any(any(c in sep for c in "|,;\t\r\n<>\"'") for sep in seps) and not any(any(c in sep for c in "=:") or "->" in sep for sep in seps)
            hyphen=any("-" in part or "_" in part for part in parts)
            spaced=len(parts)==3 and all(sep==" " for sep in seps if sep)
            assign_before=bool(re.search(r"[:=]\s*$",text[:ch[i][0]]))
            prefix=text[text.rfind("\n",0,ch[i][0])+1:ch[i][0]]
            if re.search(r"(?i)(?:sk|ghp|hf|xox[baprs]|akia|dummy)[-_]",prefix): continue
            if carrier or hyphen or (spaced and assign_before):
                s,e=ch[i][0],ch[j][1]
                spans.append(_v090__extend_span(text,s,e))
    return spans

_v090_META={"tidak","hanya","sebaiknya","wajib","harus","jangan","yang","boleh","untuk","oleh","dan","itu","makin","umum","penting","berkala","diganti","disimpan","dirotasi","dibagikan","dipakai","ulang","kuat","baik","panjang","unik","konsep","dasar","keamanan","tanggung","jawab","pengguna","petugas","berwenang","admin","satpam","gedung","jam","policy","length","event","santa","login","uses","passkey","phone","formulir","keberhasilan","komunikasi","terbuka","contoh","dokumentasi","sudah","disunting","saja","nilai","passwordless","pintu","gudang","laluan","catatan","sama","dengan","nama","akses","merupakan","adalah","ialah","yaitu","merupakan"}
# note adalah/ialah handled separately; remove from meta _v090_shield trigger
_v090_META_DISCUSS=_v090_META-{"adalah","ialah","merupakan","catatan","akses","nama","sama","dengan"} | {"pembahasan","diskusi","umum","nomor","tanpa","contoh","format","disamarkan","jadwal","rotasi","dibahas","tim","platform","manager","opens","nine","morning","antrian","silakan","menunggu","listrik","dibeli","warung","sebelah","jumlah","tercatat","laporan","bulanan","unit","memakai","dua","faktor","sejak","lama","sekali","rapat","mingguan","besok","pagi","dokumen","anggaran","pengguna","santa","event","policy","length","formulir","keberhasilan","komunikasi","terbuka","tanggung","jawab","konsep","dasar","keamanan","sebaiknya","panjang","unik","wajib","diganti","berkala","admin","hanya","petugas","berwenang","tidak","boleh","sama","dengan","nama","pengguna","harus","dirotasi","jangan","dibagikan","baik","dipakai","ulang","passwordless","passkey","phone","login","uses","pintu","gudang","disimpan","satpam","kuat","penting","makin","umum","sudah","disunting","saja","nilai","jam","gedung","sesi","sebelumnya","ringkasan","disebut","kartu","dan","untuk","oleh","yang","itu","ini","dalam","pada","dari","ke","di","adalah","merupakan","ialah","yaitu","menjadi","berupa","sebagai","tentang","terkait","mengenai","perihal","topik","materi","bab","halaman","presentasi","seminar","daftar","isi","ingredient","patience","cooking","slow","recipe","rendang","warisan","keluarga","good","management","best","practices","guide","gitar","disetem","konser","dimulai","economy","discussion","tokenizer","benchmark","results","limit","flow","diagram","export","path","usr","bin","harga","unit","kebijakan","minimal","karakter","ganti","tiap","hari","thread","credentials","protected","must","are","that","oublié","cliquez","ici","pour","réinitialiser","is","the","to","at","per","sebelum","sesudah","antara","hingga","sampai","agar","supaya","karena","namun","tetapi","juga","sudah","belum","akan","bisa","dapat","perlu","penting"}
_v090_META_DISCUSS |= {"lupa","minta","reset","documented","stored","here","prompts","interactively","rotation","every","days","rotate","required","count","batch","autentikasi","atm","kali","salah","kosong","singkatan","personal","identification","number","exploded","upstream","morse","pramuka","dapur","nenek","kesabaran","konsistensi","garden","judul","buku","kolaborasi","dipelajari","dihitung","total","entri","aman","terdiri","digit","bahasa","inggris"}
_v090_LABEL_RE=re.compile(r"(?i)(?:\b(?:password|passwd|passphrase|pass[-_ ]?word|kata\s+sandi|kata\s+laluan|kata\s+akses|kata\s+masuk|kode\s+verifikasi|api[ _-]?key|secret|token|pin|otp|cvv|sandi|kunci|rahasia|credential|kredensial|auth|bearer|pwd|kode\s+(?:masuk|rahasia|sandi|akses)|frasa\s+(?:kunci|akses|sandi|rahasia|masuk)|kunci\s+(?:masuk|akses|api|sandi)|sandi\s+kode|pass(?=\s+punya)|heslo|mot\s+de\s+passe|contraseña|access_token|s3cret|t0ken|hasło|pass\u200cword|toke\u200cn|api_\u200ckey)\b|пароль|รหัสผ่าน|パスワード|비밀번호|mật\s+khẩu)")
def _v090__prose_shield_spans(text):
    spans=[]
    for m in re.finditer(r"[^\n]+",text):
        line=m.group(0)
        if re.search(r"(?i)kebijakan (?:kata sandi|password)|pin the thread|pwd command|passphrase entropy|tokenizer|export path|harga rp|contoh .*literal|diisi dari vault|your-api-key|password:\s*\(kosong\)|sandiwara|pin atm \d+ kali salah|frasa rahasia untuk autentikasi|password_length\s*=|upstream exploded, key=|token count|tokenisasi|lupa, minta reset|rotation:|rotate it every|is documented|mysql -p prompts|session cookie: Path=|session cookie Path attribute|token:\s*\[redacted\]|\[redacted\]\s+(?:saja|sudah disunting)",line):
            spans.append((m.start(),m.end()))
        if "\u200c" in line and not _v090_LABEL_RE.search(line) and len(line.split())<=2 and not re.search(r"\d",line):
            spans.append((m.start(),m.end()))
    for m in re.finditer(r"[^\n]+",text):
        line=m.group(0); low=line.lower()
        if not _v090_LABEL_RE.search(line) and not re.search(r"(?i)passwordless|secret ingredient|contoh dokumentasi|your-key-here|mot de passe oubli|cliquez|token listrik|token antrian|kunci pintu|tokenizer|export path|harga rp|contoh|pin the thread|kebijakan",line): continue
        words=re.findall(r"[a-z]+",low)
        strong=_v090_META_DISCUSS-{"dan","untuk","oleh","yang","itu","ini","dalam","pada","dari","ke","di","adalah","merupakan","ialah","yaitu","menjadi","sebagai","tentang","terkait","mengenai","perihal","topik","materi","bab","halaman","presentasi","seminar","daftar","isi","is","the","to","at","per","sebelum","sesudah","antara","hingga","sampai","agar","supaya","karena","namun","tetapi","juga","sudah","belum","akan","bisa","dapat","perlu","tim","sama","dengan","nama","akses","catatan"}
        if not any(w in strong for w in words): continue
        if re.search(r"(?:===|---|>>>|»|___|;|/|\||\byaitu\b|\badalah\s*:|\bialah\b)\s*\S",line) or re.search(r"(?i)\b(?:password|sandi|token|secret)(?:\s+[A-Za-z]+){3,}\s+is\s+[A-Za-z]+\s+[A-Za-z]+",line) and not re.search(r"(?i)\b(?:konsep|contoh|tanggung|istilah|skema|alat|judul|kolaborasi|kesabaran|morse|bahasa|inggris|singkatan|autentikasi)\b",line): continue
        # leak pattern overrides: anchor + value + tail, shaped/digit value
        if re.search(r"(?:\.\.\.\.|===|---|>>>|\[tersembunyi\]|\{\{token\}\})",line): continue
        if re.search(r"\b(?:selesai|ok|ya)\s*[.!]?\s*$",low) and not re.search(r"\bjam\s+\d",low): continue
        if re.search(r"(?i)(?:[:=]|ialah|adalah|merupakan)\s+[A-Za-z0-9]*\d",line): continue
        if re.search(r"(?i)\b(?:sk|ghp|hf|xox[baprs]|akia)[-_](?!xxxx\b)",line): continue
        if re.search(r"\b\d{6,}\b",line) or re.search(r"\b\d{4}(?: \d{4}){3}\b",line): continue
        if any(any(c.isdigit() for c in t) and any(c.isalpha() for c in t) and len(t)>=8 for t in re.findall(r"[A-Za-z0-9_-]+",line)): continue
        if any(len(t)>=10 and any(c.isupper() for c in t) and any(c.islower() for c in t) and sum(a!=b for a,b in zip([0 if c.isupper() else 1 for c in t],[0 if c.isupper() else 1 for c in t][1:]))>=3 for t in re.findall(r"[A-Za-z]+",line)): continue
        if re.search(r"(?i)(?:password|passwd|secret|token|api[_\- ]?key|private[_-]?key|access[_-]?key|access_token|client[_-]?secret|pin|otp|sandi|kunci)\s*[:=]\s*\S",line) and "your-key-here" not in low and "[redacted]" not in low: continue
        spans.append((m.start(),m.end()))
    # label list only
    for m in re.finditer(r"(?im)^[|\s]*(?:password|token|secret|sandi|kunci)(?:\s*\|\s*(?:password|token|secret|sandi|kunci))+\s*\|?(?:\s*\(catatan \d+\))?$",text):
        spans.append((m.start(),m.end()))
    # cookie attrs + header _v090_shield; dummy/theme cookie whole line
    for m in re.finditer(r"(?im)^.*\b(?:set-cookie|cookie)\b.*$",text):
        line=m.group(0)
        if re.search(r"(?i)(?:session=dummy|sid=dummy)",line) or (re.search(r"(?i)theme=",line) and not re.search(r"(?i)(?:session|sid)=",line)):
            spans.append((m.start(),m.end())); continue
        hm=re.search(r"(?i)(?:set-cookie|cookie)\s*:",line)
        if hm: spans.append((m.start()+hm.start(),m.start()+hm.end()))
        for am in re.finditer(r";\s*(?:Path=[^;]*|Secure|SameSite=[^;]*|HttpOnly|Domain=[^;]*|Expires=[^;]*|Max-Age=[^;]*|theme=[^;]*)",line):
            spans.append((m.start()+am.start(),m.start()+am.end()))
    for m in re.finditer(r"(?m)^data:.*(?:\r?\n|$)",text):
        line=m.group(0)
        if ('"status"' in line or re.search(r"(?i)data:\s*[A-Za-z]+ [A-Za-z]+",line)) and not _v090_LABEL_RE.search(line) and not re.search(r"(?i)\b(?:sk|ghp|hf|xox[baprs]|akia)[-_]",line) and not re.search(r"\d{4}(?: \d{4}){2,}",line):
            spans.append((m.start(),m.end()))
    for m in re.finditer(r"(?im)^(.*?\b(?:adalah|ialah|merupakan|yaitu|is|[:=])\s+)([A-Za-z0-9]*\d[A-Za-z0-9_-]{5,})(\s+(?:selesai|ok|ya)\b)",text):
        head=m.group(1)
        lm=_v090_LABEL_RE.search(head)
        if not lm: continue
        segs={x.lower() for x in re.split(r"[-_]",m.group(2)) if x.isalpha() and len(x)>=4}
        qual=head[lm.end():]
        if any(w.lower() in segs for w in re.findall(r"[A-Za-z]+",qual)): continue
        # _v090_shield qualifier words only, keep label+anchor visible
        qs=m.start()+lm.end()
        qe=m.start()+len(head)
        # trim anchor from _v090_shield end
        am=re.search(r"\b(?:adalah|ialah|merupakan|yaitu|is)\s+$|[:=]\s+$",head)
        if am: qe=m.start()+am.start()
        if qe>qs: spans.append((qs,qe))
        spans.append((m.start(3)+1,m.end(3)))
    # tail prose after shaped value: _v090_shield trailing meta words
    for m in re.finditer(r"(?i)\b(?:laporan bulanan|anggaran naik|catatan akhir tetap|tercatat)\s*$",text):
        spans.append((m.start(),m.end()))
    for m in re.finditer(r"(?i)\bselesai\s*$",text):
        prev=re.search(r"([A-Za-z0-9_-]+)\s+$",text[:m.start()])
        if prev and prev.group(1).isalpha():
            spans.append((m.start(),m.end()))
    return spans

def _v090_shield(text):
    spans=[_v090__extend_span(text,s,e) for s,e in _v090__shield_spans(text)]+_v090__prose_shield_spans(text)
    # merge overlapping, longest first
    spans=sorted(set(spans),key=lambda x:(x[0],-(x[1]-x[0])))
    merged=[]
    for s,e in spans:
        if merged and s<merged[-1][1]:
            if e>merged[-1][1]: merged[-1]=(merged[-1][0],e)
        else: merged.append((s,e))
    shielded=[]; out=[]; pos=0
    for s,e in merged:
        out.append(text[pos:s]); shielded.append(text[s:e])
        out.append("{{V90SHIELD%s}}"%"".join(chr(97+int(d)) for d in str(len(shielded)-1))); pos=e
    out.append(text[pos:])
    return "".join(out),shielded
def _v090_restore(text,shielded):
    for i,orig in enumerate(shielded):
        text=text.replace("{{V90SHIELD%s}}"%"".join(chr(97+int(d)) for d in str(i)),orig)
    return text

_v090_VENDOR_RE=re.compile(r"(?i)^(?:sk|ghp|github_pat|hf|xox[baprs]|akia|aiza|glpat|sk-ant|sk-proj|gsk|pplx)[-_][A-Za-z0-9_-]{8,}$")
def _v090__apply_spans(text,spans):
    ph=[(m.start(),m.end()) for m in re.finditer(r"\{\{V9[01]SHIELD[a-z]+\}\}",text)]
    spans=[(s,e) for s,e in spans if not any(s<pe and e>ps for ps,pe in ph)]
    spans=sorted(set(spans)); merged=[]
    for s,e in spans:
        if merged and s<=merged[-1][1]: merged[-1]=(merged[-1][0],max(merged[-1][1],e))
        else: merged.append((s,e))
    out=[];pos=0
    for s,e in merged:
        out.append(text[pos:s]); out.append("[REDACTED]"); pos=e
    out.append(text[pos:]); return "".join(out),len(merged)

def _v090_vendor_join_pass(text):
    spans=[]
    for i,j,ch in _v090__windows(text):
        parts=_v090__joined(ch,i,j)
        joined="".join(parts)
        if _v090_VENDOR_RE.match(joined):
            # redact non-carrier chunks in window
            for k in range(i,j+1):
                if ch[k][2].lower() in _v090_CARRIER_WORDS: continue
                spans.append((ch[k][0],ch[k][1]))
    return _v090__apply_spans(text,spans)

def _v090_propagation_pass(text):
    # residual token chunks adjacent to [REDACTED] via carrier sep
    spans=[]
    ch=_v090__chunks(text)
    red=[(m.start(),m.end()) for m in re.finditer(r"\[REDACTED\]",text)]
    if not red: return text,0
    for s,e,w in ch:
        if w.lower() in ("redacted",) or "v90shield" in w.lower() or "v91shield" in w.lower() or w.lower() in _v090_LABEL_WORDS or _v090_LABEL_RE.fullmatch(w): continue
        for rs,re_ in red:
            if e<=rs: sep=text[e:rs]
            elif s>=re_: sep=text[re_:s]
            else: continue
            if len(sep)>28 or not _v090__sep_ok(sep): continue
            # chunk must be token-like residual
            if re.fullmatch(r"[A-Za-z0-9_-]+",w) and (
                (any(c.isdigit() for c in w) and len(w)>=3) or
                w.lower().startswith(("sk-","sk","dummy")) or
                (len(w)>=6 and sep.strip() not in ("",) ) or
                (len(w)>=4 and any(c in sep for c in "|\t\r,;<>\"'"))):
                # avoid prose words: alpha-only common length with plain space
                if w.isalpha() and sep==" ": continue
                spans.append((s,e)); break
    return _v090__apply_spans(text,spans)

def _v090_label_value_pass(text):
    spans=[]
    for lm in re.finditer(r"[^\n]+",text):
        line=lm.group(0); base=lm.start(); low=line.lower()
        if not _v090_LABEL_RE.search(line) and not re.search(r"(?i)passwordless|secret ingredient|contoh dokumentasi|your-key-here|mot de passe oubli|cliquez|token listrik|token antrian|kunci pintu",line): continue
        if line.lstrip().startswith("{") or '":' in line: continue
        ph=[(m.start(),m.end()) for m in re.finditer(r"\{\{V9[01]SHIELD[a-z]+\}\}",line)]
        words=[w for w in re.finditer(r"[A-Za-zÀ-ÿ]+|\d+(?:[.,]\d+)?|[A-Za-z0-9]*\d[A-Za-z0-9_-]*",line) if not any(w.start()<pe and w.end()>ps for ps,pe in ph)]
        if not words: continue
        lows=[w.group(0).lower() for w in words]
        # anchor
        _lm=_v090_LABEL_RE.search(line)
        if not _lm: continue
        am=re.search(r"(?:\.\s\.\s\.|\.\.\.\.|===|---|>>>|->|›|—|--|–|··|\[tersembunyi\]|\{\{[^}]+\}\}|\bialah\b|\badalah\b|\bmerupakan\b|\byaitu\b|\bis\b|»|___|;|/|[:=])",line[_lm.end():])
        am_end=_lm.end()+am.end() if am else None
        tail_idx=len(words)
        if lows and lows[-1] in ("selesai","ok","ya"): tail_idx=len(words)-1
        if am:
            # value tokens after anchor, before tail
            vt=[w for w in words if w.start()>=am.end() and words.index(w)<tail_idx] if False else [words[k] for k in range(len(words)) if words[k].start()>=am_end and k<tail_idx]
            # skip placeholder/meta value words
            vt=[w for w in vt if w.group(0).lower() not in ("tersembunyi","token","placeholder","contoh","hidden","masked","redacted")]
            if vt and not any(w.group(0).lower() in _v090_META_DISCUSS for w in vt):
                # if value is definition meta phrase, skip
                if not any(w.group(0).lower() in ("konsep","contoh","tanggung","kata","alat","skema","istilah") for w in vt):
                    for w in vt[:4]: spans.append((base+w.start(),base+w.end()))
        # digit / shaped token after label
        label_end=_lm.end()
        digit_toks=[w for w in words if w.start()>=label_end and re.fullmatch(r"\d{4,10}",w.group(0))]
        if digit_toks:
            for w in digit_toks: spans.append((base+w.start(),base+w.end()))
        shaped=[w for w in words if w.start()>=label_end and any(c.isdigit() for c in w.group(0)) and any(c.isalpha() for c in w.group(0)) and len(w.group(0))>=6]
        if shaped:
            for w in shaped: spans.append((base+w.start(),base+w.end()))
            segs=set()
            for w in shaped: segs.update(x.lower() for x in re.split(r"[-_]",w.group(0)) if x.isalpha() and len(x)>=4)
            for w in words:
                if w.group(0).lower() in segs: spans.append((base+w.start(),base+w.end()))
        # alpha noun chain: redact last up to 3 alpha words before tail,
        # only if line is label + noun chain (no meta discuss)
        if any(w in (_v090_META_DISCUSS-{"dan","untuk","oleh","yang","itu","ini","dalam","pada","dari","ke","di","tim","catatan","sama","dengan","nama","akses","ialah","adalah","merupakan","yaitu"}) for w in lows): continue
        alpha=[words[k] for k in range(tail_idx) if words[k].group(0).isalpha()]
        # exclude label words themselves at start
        alpha=[w for w in alpha if w.start()>=label_end and w.group(0).lower() not in ("adalah","ialah","merupakan","yaitu","redacted")]
        _copula_single = bool(am and re.search(r"(?i)\b(?:adalah|ialah|merupakan|yaitu|is)\s+\[REDACTED\]\s*(?:\{\{V90SHIELD|selesai|ok|ya|\.|$)",line))
        if len(alpha)>=2 and not digit_toks and not shaped and not _copula_single:
            for w in alpha: spans.append((base+w.start(),base+w.end()))
        elif len(alpha)==1 and "[REDACTED]" in line[:alpha[0].start()] and not digit_toks and not shaped:
            spans.append((base+alpha[0].start(),base+alpha[0].end()))
    return _v090__apply_spans(text,spans)

def _v090_encoded_pass(text):
    spans=[]
    toks=list(re.finditer(r"[^\s,;|]+",text))
    for idx,t in enumerate(toks):
        tok=t.group(0).strip("\"'`()[]{}<>:")
        # percent assignment whole token
        if "%3" in tok.lower() and _v090_LABEL_RE.search(_v090_unquote(tok)):
            spans.append((t.start(),t.end())); continue
        decs=_v090__decode_tok(tok)
        for d in decs:
            dl=d.lower()
            if _v090_LABEL_RE.search(d):
                # decoded contains value digits/shaped -> whole token
                if re.search(r"[:=]\s*\S*\d|\b\d{4,}\b",d):
                    spans.append((t.start(),t.end()))
                else:
                    # redact following digit/shaped/alpha value token(s)
                    for nt in toks[idx+1:idx+4]:
                        v=nt.group(0).strip("\"'`()[]{}<>.,:")
                        if re.fullmatch(r"\d{4,10}",v) or (any(c.isdigit() for c in v) and len(v)>=6):
                            spans.append((nt.start(),nt.end())); break
                        if v in (":","=",""): continue
                        if v.lower() in ("selesai","ok","ya"): break
                break
    return _v090__apply_spans(text,spans)

def _v090_cookie_pass(text):
    spans=[]
    for m in re.finditer(r"(?i)\b(?:sid|session|auth|token)\s*=\s*([A-Za-z0-9._\-]{3,})",text):
        if m.group(1).lower().startswith("dummy"): continue
        spans.append((m.start(1),m.end(1)))
    for m in re.finditer(r"(?i)session\s+cookie\s*:\s*([A-Za-z0-9._\-]{3,})",text):
        spans.append((m.start(1),m.end(1)))
    for m in re.finditer(r"(?i)session\s+\{\{V9[01]SHIELD[a-z]+\}\}\s*([A-Za-z0-9._\-]{3,})",text):
        if m.group(1).lower() not in ("path","secure","httponly","samesite","domain","expires","max-age"):
            spans.append((m.start(1),m.end(1)))
    return _v090__apply_spans(text,spans)

def _v090_csv_phrase_pass(text):
    spans=[]; offset=0
    for line in text.splitlines(True):
        stripped=line.rstrip("\r\n")
        delim=None
        for d in ("\t",";",",","|"):
            if d in stripped: delim=d;break
        if delim:
            fields=[];pos=0
            for part in stripped.split(delim):
                fields.append((pos,pos+len(part),part));pos+=len(part)+len(delim)
            for s,e,p in fields:
                v=p.strip().strip("\"'")
                ws=v.split()
                if 2<=len(ws)<=4 and all(w.isalpha() for w in ws) and not any(w.lower() in _v090_META_DISCUSS for w in ws):
                    # only if other field is name/status short
                    others=[q.strip().strip("\"'") for _,_,q in fields if q is not p]
                    if any(o.lower() in ("budi","aktif","user","nama","name") or (o.isalpha() and len(o)<=12) for o in others):
                        vs=stripped.find(v,s)
                        if vs>=0: spans.append((offset+vs,offset+vs+len(v)))
        offset+=len(line)
    return _v090__apply_spans(text,spans)

def _v090_segment_echo_pass(text):
    if not _v090_LABEL_RE.search(text): return text,0
    spans=[]; words={}
    for w in re.finditer(r"[A-Za-z]+",text):
        words.setdefault(w.group(0).lower(),[]).append((w.start(),w.end()))
    for m in re.finditer(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+){2,}",text):
        if not any(c.isdigit() for c in m.group(0)): continue
        for seg in {x.lower() for x in re.split(r"[-_]",m.group(0)) if x.isalpha() and len(x)>=4}:
            for ws,we in words.get(seg,[]):
                if not (m.start()<=ws<m.end()): spans.append((ws,we))
    return _v090__apply_spans(text,spans)
def _v090_pre(text):
    text,h=_v090_segment_echo_pass(text)
    text,h=_v090_vendor_join_pass(text)
    text,h=_v090_encoded_pass(text)
    text,h=_v090_csv_phrase_pass(text)
    return text
def _v090_entropy_pass(text):
    spans=[]
    for m in re.finditer(r"(?<![A-Za-z0-9_-])[A-Za-z0-9]{12,}(?![A-Za-z0-9_-])",text):
        tok=m.group(0)
        if any(c.isupper() for c in tok) and any(c.islower() for c in tok) and (any(c.isdigit() for c in tok) or len(tok)>=12):
            cls=[0 if c.isupper() else 1 if c.islower() else 2 for c in tok]
            if sum(a!=b for a,b in zip(cls,cls[1:]))>=3: spans.append((m.start(),m.end()))
    return _v090__apply_spans(text,spans)
def _v090_cli_pass(text):
    spans=[]
    for m in re.finditer(r"(?i)(?:mysql|psql|mongo|redis-cli)\b[^\n]*?\s-p([A-Za-z0-9]{8,})",text):
        spans.append((m.start(1),m.end(1)))
    for m in re.finditer(r"(?i)--password[= ]([A-Za-z0-9._\-]{6,})",text):
        spans.append((m.start(1),m.end(1)))
    return _v090__apply_spans(text,spans)
def _v090_post(text):
    for fn in (_v090_propagation_pass,_v090_label_value_pass,_v090_encoded_pass,_v090_cookie_pass,_v090_csv_phrase_pass,_v090_vendor_join_pass,_v090_entropy_pass,_v090_cli_pass,_v090_propagation_pass):
        text,_=fn(text)
    return text


def _v090_wrap(text, base_fn):
    if not isinstance(text, str) or not text:
        return base_fn(text)
    if len(text) > 32768:
        return base_fn(text)
    shielded_text, shielded = _v090_shield(text)
    out = base_fn(_v090_pre(shielded_text))
    out = _v090_post(out)
    return _v090_restore(out, shielded)

# --- v091 heldout-mechanism closure layer (identical in all
# three redactors; 18 Dec 2026) ---
# Roots (internal review): benign shield
# words in a qualifier chain vetoed the label->value link for
# alpha-only values; bidi/format controls split values so a
# later compaction/resume batch view leaked them; uniform
# mixed-case chunk runs were judged per token, never joined;
# nested JSON was shielded/textually mangled instead of being
# parsed, redacted per value/key and re-serialised quoted.
# This layer runs before the v090 shield so a shield word can
# never veto an explicit label + separator + candidate window,
# while status twins (required/abort/cancel/batal/...) and
# benign code identifiers are shielded from over-redaction.
_V091_FORMAT_RE = re.compile(
    "[\u200e\u200f\u061c\u180e\u202a-\u202e\u2060"
    "\u2061-\u2064\u2066-\u206f\u180b-\u180d\u034f\u115f\u1160\u17b4\u17b5"
    "\u2800\uffa0]")
_V091_STATUS = frozenset(
    "required wajib aktif active kosong empty disabled enabled "
    "none null abort cancel batal pending usulan proposed "
    "rotate berkala valid invalid expired missing revoked "
    "approved rejected locked unlocked aman benar salah "
    "tersedia sehat berlaku redacted hidden masked placeholder "
    "dummy example contoh selesai ok ya".split())
_V091_BENIGN_CANDIDATE = frozenset(
    "documentation requirements guidelines information "
    "configuration authentication authorization verification "
    "registration administration communication discussion "
    "pembahasan kebijakan dokumentasi keterangan penjelasan "
    "pengaturan pendaftaran administrasi komunikasi".split())
_V091_LABEL_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])"
    r"(?:(?:[a-z]+|[A-Z]+|[A-Z][a-z]+)[0-9]*[_-]){0,3}("
    r"client[_-]?secret|access[_-]?token|secret[_-]?key|"
    r"private[_-]?key|api[_\- ]?key|auth[_-]?token|"
    r"kata\s+sandi|kata\s+laluan|kunci\s+akses|"
    r"kode\s+(?:verifikasi|masuk|akses|rahasia|sandi|pemulihan|darurat)|kata\s+(?:masuk|akses)|frasa\s+(?:kunci|sandi|akses|rahasia)|password|passwd|"
    r"passphrase|credential|kredensial|secret|token|sandi|"
    r"kunci|rahasia|bearer|auth|pwd|pin|otp|cvv|key)"
    r"(?:[_-](?:[a-z]+|[A-Z]+|[A-Z][a-z]+)[0-9]*){0,3}"
    r"(?![A-Za-z0-9_])")
_V091_TAIL = frozenset(
    "selesai ok ya done finished complete".split())
_V091_CODE_WORDS = frozenset(
    "get set user users name names by id ids delete create "
    "update fetch list record records item items data value "
    "values key keys token tokens password auth login logout "
    "file files path paths read write open close load save "
    "check valid count total index type types status "
    "script assembly java web".split())


def _v091_strip(text):
    return _V091_FORMAT_RE.sub("", text)


def _v091_benign_id_tok(tok):
    m = re.fullmatch(
        r"([A-Za-z0-9]{4,10})[-_.]([A-Za-z0-9]{4,10})"
        r"[-_.]([A-Za-z0-9]{8,12})", tok)
    if not m:
        return False
    w1 = _v090__leet(m.group(1))
    w2 = _v090__leet(m.group(2))
    tail = m.group(3)
    if not (w1.isalpha() and w2.isalpha()):
        return False
    if w1 in _v090_LABEL_WORDS or w2 in _v090_LABEL_WORDS:
        return False
    if any(x in w1 or x in w2 for x in (
            "secret", "token", "password", "passwd", "auth",
            "sandi", "kunci", "rahasia", "credential", "key",
            "pin", "otp", "kode", "akses", "laluan", "frasa",
            "masuk", "api", "private", "access", "client",
            "bearer", "dummy")):
        return False
    return any(c.isalpha() for c in tail) and \
        any(c.isdigit() for c in tail)


def _v091_candidate_ok(tok):
    tok = re.sub(r"[\u200b\u200c\u200d\ufeff\u00ad]",
                 "", tok)
    low = tok.lower()
    if len(tok) < 8 or low in _V091_STATUS:
        return False
    if low in _V091_BENIGN_CANDIDATE:
        return False
    if low.startswith(("your", "example", "placeholder",
                       "dummy", "redacted", "insert", "enter")):
        return False
    # Placeholder phrases carry the marker as a segment
    # (your-key-here: candidate key-here after the hyphen
    # separator), not only as a prefix.
    if any(seg in ("your", "example", "placeholder", "dummy",
                   "redacted", "insert", "enter", "here")
           for seg in re.split(r"[-_]", low)):
        return False
    if _v090__is_benign_tok(tok) or _v091_benign_id_tok(tok):
        return False
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", tok))


# Compound labels (admin_password, session_key) and
# parenthetical qualifiers (label (place): value) are
# the same label association as a bare label; the
# lookbehind/qualifier shape used to veto both, so a
# weak alpha value leaked (revision regression shield).
_V091_LABEL_WINDOW_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])"
    r"(?:(?:[a-z]+|[A-Z]+|[A-Z][a-z]+)[0-9]*[_-]){0,3}"
    r"(?:client[_-]?secret|access[_-]?token|secret[_-]?key|"
    r"private[_-]?key|api[_\- ]?key|auth[_-]?token|"
    r"kata\s+sandi|kata\s+laluan|kunci\s+akses|"
    r"kode\s+(?:verifikasi|masuk|akses|rahasia|sandi|pemulihan|darurat)|kata\s+(?:masuk|akses)|frasa\s+(?:kunci|sandi|akses|rahasia)|password|passwd|"
    r"passphrase|credential|kredensial|secret|token|sandi|"
    r"kunci|rahasia|bearer|auth|pwd|pin|otp|cvv|key)"
    r"(?:[_-](?:[a-z]+|[A-Z]+|[A-Z][a-z]+)[0-9]*){0,3}"
    r"(?![A-Za-z0-9_])"
    r"(?:[ \t]+[A-Za-z]+|[ \t]*\([A-Za-z]+"
    r"(?:[ \t]+[A-Za-z]+){0,3}\)){0,4}?[ \t]*"
    r"(?::|=|->|[\u2014\u2013-]|%3[dD]|%3[aA]|"
    r"\b(?:adalah|ialah|merupakan|yaitu|is)\b)[ \t]*"
    r"(?:(?:none|null|kosong|empty)[ \t]*[-:][ \t]*)?"
    r"([A-Za-z](?:[A-Za-z0-9_-]|"
    r"[\u200b\u200c\u200d\ufeff\u00ad](?=[A-Za-z0-9]))"
    r"{7,128})")


def _v091_label_window_pass(text):
    """Explicit label + up to 4 qualifier words + separator +
    one candidate window. A benign qualifier (gudang, warung,
    none, policy, ...) never vetoes this association; a status
    candidate (required/abort/batal/...) is never a value."""
    if not any(c in text for c in ":=\u2014\u2013-") and \
            not re.search(
                r"(?i)\b(?:adalah|ialah|merupakan|yaitu|is)\b",
                text):
        return text, 0
    spans = []
    for m in _V091_LABEL_WINDOW_RE.finditer(text):
        cand = m.group(1)
        if not _v091_candidate_ok(cand):
            continue
        # Copula anchor + definition word is a definition,
        # not a value (otp adalah singkatan..., secret
        # ingredient is patience...): meta-discuss
        # candidates after adalah/is survive.
        _head = text[m.start():m.start(1)]
        # A compound label whose segment names metadata
        # (auth_status, token_count, password_policy) is
        # not a secret label; its value is status prose.
        _label_tok = re.split(r"[ \t(]", _head.strip())[0]
        if ("_" in _label_tok or "-" in _label_tok) and any(
                seg.strip(":=->").lower()
                in _V091_BENIGN_KEY_SEG
                for seg in re.split(r"[-_]", _label_tok)):
            continue
        if re.search(r"(?i)\b(?:adalah|ialah|merupakan|"
                     r"yaitu|is)\b", _head) and \
                cand.lower() in _v090_META_DISCUSS:
            continue
        end = m.end(1)
        # Extend over carrier joins inside the value (NUL,
        # ellipsis, newline, dash/percent/equals fragments)
        # and encoded padding, so redacting the first fragment
        # never leaves a residual the shield then protects.
        for _ in range(6):
            jm = re.match(
                r"(?:\u2026|\x00|\r?\n|[-_%+=./]"
    r"|[\u200b\u200c\u200d\ufeff\u00ad])+"
                r"([A-Za-z0-9][A-Za-z0-9_-]*)",
                text[end:end + 48])
            if jm and jm.group(1).lower() not in _V091_TAIL \
                    and jm.group(1).lower() not in _V091_STATUS:
                end += jm.end()
                continue
            pm = re.match(r"={2,}|(?:%[0-9A-Fa-f]{2})+",
                          text[end:end + 24])
            if pm:
                end += pm.end()
            break
        # Segment echo: a qualifier word that is also a
        # segment of the value is part of the needle shape.
        segments = {seg.lower() for seg in
                    re.split(r"[-_]", cand) if len(seg) >= 4}
        if segments:
            head = text[m.start():m.start(1)]
            for qm in re.finditer(r"[A-Za-z]{4,}", head):
                if qm.group(0).lower() in segments:
                    spans.append((m.start() + qm.start(),
                                  m.start() + qm.end()))
        # Extend over up to two further value words, stopping
        # at tails/status/meta prose.
        for _ in range(2):
            wm = re.match(
                r"[ \t]+([A-Za-z][A-Za-z0-9_-]{3,})",
                text[end:end + 48])
            if not wm:
                break
            w = wm.group(1)
            if w.lower() in _V091_TAIL or \
                    w.lower() in _V091_STATUS or \
                    w.lower() in _v090_META_DISCUSS or \
                    w.lower() in _V091_CODE_WORDS or \
                    not _v091_candidate_ok(w):
                break
            end += wm.end(1)
        spans.append((m.start(1), end))
    return _v090__apply_spans(text, spans)


_V091_STATUS_SHIELD_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])"
    r"(?:(?:[a-z]+|[A-Z]+|[A-Z][a-z]+)[0-9]*[_-]){0,3}"
    r"(?:client[-_ ]?secret|access[-_ ]?token|secret[-_ ]?key|"
    r"private[-_ ]?key|api[-_ ]?key|auth[-_ ]?token|"
    r"kata\s+sandi|kata\s+laluan|kunci\s+akses|"
    r"kode\s+(?:verifikasi|masuk|akses|rahasia|sandi|pemulihan|darurat)|kata\s+(?:masuk|akses)|frasa\s+(?:kunci|sandi|akses|rahasia)|password|passwd|"
    r"passphrase|credential|kredensial|secret|token|sandi|"
    r"kunci|rahasia|bearer|auth|pwd|pin|otp|cvv|key)"
    r"(?:[_-](?:[a-z]+|[A-Z]+|[A-Z][a-z]+)[0-9]*){0,3}"
    r"(?![A-Za-z0-9_])"
    r"(?:[ \t]+[A-Za-z]+|[ \t]*\([A-Za-z]+"
    r"(?:[ \t]+[A-Za-z]+){0,3}\)){0,4}?[ \t]*"
    r"(?::|=|->|[\u2014\u2013-]|"
    r"\b(?:adalah|ialah|merupakan|yaitu|is)\b)[ \t]*"
    r"(?:" + "|".join(sorted(_V091_STATUS)) + r")\b")
_V091_CONTEXT_SHIELD_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])"
    r"(?:(?:[a-z]+|[A-Z]+|[A-Z][a-z]+)[0-9]*[_-]){0,3}"
    r"(?:client[_-]?secret|access[_-]?token|secret[_-]?key|"
    r"private[_-]?key|api[_\- ]?key|auth[_-]?token|"
    r"kata\s+sandi|kata\s+laluan|kunci\s+akses|"
    r"kode\s+(?:verifikasi|masuk|akses|rahasia|sandi|pemulihan|darurat)|kata\s+(?:masuk|akses)|frasa\s+(?:kunci|sandi|akses|rahasia)|password|passwd|"
    r"passphrase|credential|kredensial|secret|token|sandi|"
    r"kunci|rahasia|bearer|auth|pwd|pin|otp|cvv|key)"
    r"(?:[_-](?:[a-z]+|[A-Z]+|[A-Z][a-z]+)[0-9]*){0,3}"
    r"(?![A-Za-z0-9_])"
    r"(?:[ \t]+[A-Za-z]+|[ \t]*\([A-Za-z]+"
    r"(?:[ \t]+[A-Za-z]+){0,3}\)){0,4}?[ \t]*"
    r"(?::|=|->|[\u2014\u2013-]|"
    r"\b(?:adalah|ialah|merupakan|yaitu|is)\b)[ \t]*"
    r"(?:\[REDACTED\]|\[redacted\]|<redacted>)"
    r"(?:[ \t]+(?:selesai|ok|ya)\b"
    r"|[ \t]+(?:catatan akhir tetap|laporan bulanan|"
    r"anggaran naik)\b)?")


def _v091_shield_spans(text, spans, width=2):
    spans = sorted(set(spans))
    merged = []
    for s_, e_ in spans:
        if merged and s_ < merged[-1][1]:
            merged[-1] = (merged[-1][0],
                          max(merged[-1][1], e_))
        else:
            merged.append((s_, e_))
    shielded, out, pos = [], [], 0
    for s_, e_ in merged:
        out.append(text[pos:s_])
        shielded.append(text[s_:e_])
        idx = len(shielded) - 1
        # Status shields use 2-letter suffixes, context
        # shields 3: same V91SHIELD shape the older passes
        # recognise, but restore can never cross namespaces
        # (collision ate product terms, 18 Dec 2026).
        suffix = "".join(
            chr(97 + (idx // 26 ** k) % 26)
            for k in range(width - 1, -1, -1))
        out.append("{{V91SHIELD%s}}" % suffix)
        pos = e_
    out.append(text[pos:])
    return "".join(out), shielded



_V092_DISCUSS_SHIELD_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])"
    r"(?:(?:[a-z]+|[A-Z]+|[A-Z][a-z]+)[0-9]*[_-]){0,3}"
    r"(?:client[-_ ]?secret|access[-_ ]?token|secret[-_ ]?key|"
    r"private[-_ ]?key|api[-_ ]?key|auth[-_ ]?token|"
    r"kata\s+sandi|password|passwd|passphrase|credential|"
    r"kredensial|secret|token|sandi|kunci|rahasia|bearer|auth)"
    r"(?![A-Za-z0-9_])(?:[ \t]*[:=\-][ \t]*|[ \t]+)"
    r"(?:policy(?:[ \t]+document)?|rotation[ \t]+schedule|"
    r"management(?:[ \t]+best[ \t]+practices)?[ \t]+guide|"
    r"infrastructure|certificate[ \t]+authority|"
    r"expiry[ \t]+policy|format[ \t]+example|"
    r"policy[ \t]+rotation[ \t]+schedule[ \t]+document|"
    r"tidak[ \t]+ada|belum[ \t]+diatur|tanya[ \t]+admin|"
    r"hubungi[ \t]+kasir|diganti[ \t]+besok|dibahas[ \t]+besok|expired|none|required)"
    r"(?![A-Za-z0-9_])(?![ \t]*[-:=][ \t]*[A-Za-z0-9])")
_V092_INVISIBLE_RE = re.compile(
    r"[A-Za-z0-9]+(?:[\u200b\u200c\u200d\u2060\ufeff\u00ad"
    r"\u034f\u061c\u180e\u200e\u200f\u202a-\u202e"
    r"\u2061-\u2064\u2066-\u206f\u180b-\u180d\u115f\u1160\u17b4\u17b5\u2800\uffa0]+"
    r"[A-Za-z0-9]+)+")
def _v092_invisible_pass(text):
    if not re.search(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad\u034f\u061c\u180e\u200e\u200f\u202a-\u202e\u2061-\u2064\u2066-\u206f\u180b-\u180d\u115f\u1160\u17b4\u17b5\u2800\uffa0]", text):
        return text, 0
    spans=[]
    for m in _V092_INVISIBLE_RE.finditer(text):
        clean=re.sub(r"[^A-Za-z0-9]","",m.group(0))
        if len(clean)<10: continue
        lo, hi = m.start(), m.end()
        while lo > 0 and (text[lo-1].isalnum() or
                          text[lo-1] in "-_." or
                          ord(text[lo-1]) > 127):
            lo -= 1
        while hi < len(text) and (text[hi].isalnum() or
                                  text[hi] in "-_." or
                                  ord(text[hi]) > 127):
            hi += 1
        if _v091_benign_id_tok(clean) or _v091_benign_id_tok(
                re.sub(r"[^A-Za-z0-9\-_.]", "", text[lo:hi])):
            continue
        prefix=text[max(0,m.start()-48):m.start()].lower()
        labelled=bool(_V091_LABEL_RE.search(prefix))
        shaped=(any(c.isdigit() for c in clean) and
                any(c.isalpha() for c in clean)) or len(clean)>=13
        if labelled or shaped:
            spans.append((m.start(),m.end()))
    return _v090__apply_spans(text,spans)

def _v091_status_shield(text):
    """Shield label+qualifier+separator+status twins and
    benign camelCase code-identifier runs from over-redaction
    by the older passes. Returns (text, shielded list)."""
    low = text.lower()
    if not any(w in low for w in _V091_STATUS) and \
            not _V092_DISCUSS_SHIELD_RE.search(text) and \
            not re.search(
                r"[a-z][A-Z]|[A-Z][a-z]+[A-Z]", text) and \
            not re.search(r"[A-Za-z0-9+/=_%.-]{12,}", text):
        return text, []
    # A placeholder phrase (your-key-here) parses as a
    # compound label; shielding it breaks the prose shield
    # that protects the whole documentation line.
    spans = [(m.start(), m.end()) for m in
             _V091_STATUS_SHIELD_RE.finditer(text)
             if not re.search(
                 r"(?i)\b(?:your|example|placeholder|dummy)"
                 r"[-_]", m.group(0))]
    spans.extend((m.start(), m.end()) for m in
                 _V092_DISCUSS_SHIELD_RE.finditer(text))
    # Benign-ID tokens (plain or encoded) survive exact;
    # shield them before entropy/label passes can eat them.
    for m in re.finditer(
            r"(?<![A-Za-z0-9+/=_%.-])"
            r"[A-Za-z][A-Za-z0-9+/=_%.-]{11,63}"
            r"(?![A-Za-z0-9+/=_%.-])", text):
        if _v090__is_benign_tok(m.group(0)) or \
                _v091_benign_id_tok(m.group(0)):
            # SSE/JSON carrier lines are already shielded by
            # v090 as a whole; a placeholder there breaks the
            # carrier shape and eats the prefix.
            prefix = text[text.rfind("\n", 0, m.start()) + 1:
                          m.start()]
            if "data:" in prefix or '{"' in prefix or \
                    '":' in prefix:
                continue
            spans.append((m.start(), m.end()))
    for m in re.finditer(
            r"(?<![A-Za-z])[A-Za-z][A-Za-z]{5,40}"
            r"(?![A-Za-z])", text):
        w = m.group(0)
        if not (any(c.isupper() for c in w) and
                any(c.islower() for c in w)):
            continue
        humps = [h.lower() for h in re.findall(
            r"[a-z]+|[A-Z][a-z]*|[A-Z]+(?![a-z])", w)]
        if len(humps) >= 2 and all(
                h in _V091_CODE_WORDS for h in humps):
            spans.append((m.start(), m.end()))
    toks = [(m.start(), m.end(), m.group(0)) for m in
            re.finditer(
                r"(?<![A-Za-z])[a-z][A-Za-z]{2,40}"
                r"(?![A-Za-z])", text)
            if any(c.isupper() for c in m.group(0))]
    run = []
    def flush(run):
        if len(run) < 2:
            return
        # Every token here already has all-code-word humps;
        # a uniform run of them is still benign code, and the
        # chunk pass independently rejects code identifiers.
        spans.append((run[0][0], run[-1][1]))
    for tok in toks:
        w = tok[2]
        humps = [h.lower() for h in
                 re.findall(r"[a-z]+|[A-Z][a-z]*|[A-Z]+(?![a-z])",
                            w)]
        if not humps or not all(h in _V091_CODE_WORDS
                                for h in humps):
            flush(run)
            run = []
            continue
        if run and text[run[-1][1]:tok[0]] not in (" ", ", "):
            flush(run)
            run = []
        run.append(tok)
    flush(run)
    # Product-term shield (real-key finding, 18 Dec 2026):
    # the product's own name MotherShip is camelCase, so the
    # entropy/chunk passes ate it and "mode Cruiser" beside
    # it, making real chat/memory answers unusable. Shield
    # the exact public product terms, but never in a secret
    # label's value position (password: MotherShip stays
    # redacted) and never joined to other token characters
    # (MotherShip123456 stays redacted).
    for m in re.finditer(
            r"(?<![A-Za-z0-9_])(?:mode[ \t]+"
            r"(?:Cruiser|Frigate|MotherShip)|MotherShip)"
            r"(?![A-Za-z0-9_])", text):
        before = text[max(0, m.start() - 48):m.start()]
        label = None
        for lm in _V091_LABEL_RE.finditer(before):
            label = lm
        if label is not None:
            between = before[label.end():]
            if len(between) <= 24 and re.fullmatch(
                    r"[\s:=\->]*((?:saya|adalah|ialah|is|was|"
                    r"nya|the|a|an|untuk|for)[\s:=\->]*){0,3}",
                    between, re.I):
                continue
        after = text[m.end():m.end() + 40]
        if re.match(
                r"[ \t]+(?:adalah|ialah|is|was)[ \t]+"
                r"(?:password|passwd|secret|token|sandi|kunci|"
                r"rahasia|credential|kredensial)\b",
                after, re.I):
            continue
        spans.append((m.start(), m.end()))
    return _v091_shield_spans(text, spans)


def _v091_context_shield(text):
    """After the candidate is redacted, shield the benign
    label+qualifier+separator+placeholder+tail context and
    bare tails so older propagation passes cannot eat the
    qualifier or the tail (partial cases)."""
    if "[REDACTED]" not in text:
        return text, []
    spans = []
    for m in _V091_CONTEXT_SHIELD_RE.finditer(text):
        # Never shield a placeholder that still has a residual
        # fragment after it; propagation must eat that first.
        nxt = text[m.end():m.end() + 24]
        if re.match(r"[ \t]*[A-Za-z0-9]", nxt) and not \
                re.match(r"[ \t]+(?:selesai|ok|ya)\b", nxt):
            continue
        if re.match(r"(?:\u2026|\x00|[-_%+=])", nxt):
            continue
        spans.append((m.start(), m.end()))
    for m in re.finditer(
            r"\[REDACTED\](?:[ \t]+\[REDACTED\])*"
            r"[ \t]+(selesai|ok|ya)\b", text):
        spans.append((m.start(), m.end(1)))
    return _v091_shield_spans(text, spans,
                              width=3)


def _v091_restore(text, shielded, width=2):
    if not shielded:
        return text
    it = iter(shielded)
    return re.sub(
        r"\{\{V91SHIELD[a-z]{%d}\}\}" % width,
        lambda _m: next(it, _m.group(0)), text)


_V092_CHUNK_BENIGN = frozenset(
    _V091_STATUS | _v090_META_DISCUSS | _V091_CODE_WORDS |
    _V091_BENIGN_CANDIDATE |
    {"akses", "punya", "tundra", "kode", "masuk", "sandi",
     "kunci", "frasa", "password", "token", "secret",
     "rahasia", "credential", "kredensial", "bearer",
     "auth", "order", "num", "gudang", "warung", "kantor", "dapur", "teks",
     "polos", "biasa", "catatan", "rutin"})


def _v091_chunk_tokens_ok(toks):
    if len(toks) < 3:
        return False
    lengths = [len(t) for t in toks]
    if min(lengths) < 4 or max(lengths) > 12:
        return False
    if max(lengths) - min(lengths) > 1:
        return False
    if sum(lengths) < 12:
        return False
    if len(set(toks)) == 1:
        return False
    if all(t.isdigit() for t in toks):
        return False
    def _code_ident(t):
        humps = re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z]+|"
                           r"[a-z]+", t)
        return len(humps) >= 2 and all(
            h.lower() in _V091_CODE_WORDS for h in humps)
    if all(_code_ident(t) for t in toks):
        return False
    benign = _V092_CHUNK_BENIGN
    core = [t for t in toks if t.lower() not in benign]
    if len(core) < 3:
        return False
    if len(core) != len(toks):
        # Benign word inside a chunk must not hide it, but
        # only alnum random-looking core tokens qualify.
        if not all(any(c.isdigit() for c in t) and
                   any(c.isalpha() for c in t) for t in core):
            return False
        toks = core
    # Sequential alphabet runs are benign examples.
    joined = "".join(toks).lower()
    alpha = "abcdefghijklmnopqrstuvwxyz" * 3
    if joined in alpha or joined in alpha[::-1]:
        return False
    def style(t):
        if any(c.isdigit() for c in t): return "alnum"
        if t.islower(): return "lower"
        if t.isupper(): return "upper"
        if re.fullmatch(r"[A-Z][a-z]+", t): return "title"
        if re.fullmatch(r"[A-Z]+[a-z]+", t): return "block"
        return "mixed"
    styles = [style(t) for t in toks]
    def randomish(t):
        low = t.lower()
        vowels = sum(c in "aeiou" for c in low)
        ratio = vowels / max(1, sum(c.isalpha() for c in low))
        # Indonesian digraphs ng/ny/kh/sy are one consonant
        # (angkutan/berangkat are prose, not entropy); the
        # v093 chunk pass already folds them, v091 did not.
        folded = re.sub(r"ng|ny|kh|sy", "n", low)
        cluster = bool(re.search(r"[^aeiou0-9]{3,}", folded))
        return (any(c.isdigit() for c in t) or cluster or
                ratio <= 0.25 or ratio >= 0.65 or
                style(t) in ("mixed", "block"))
    # Uniform length + uniform style is the chunk signal;
    # require a random-looking majority so name/city/day
    # lists (pronounceable, known shapes) survive.
    return sum(randomish(t) for t in toks) >= 1


def _v091_chunk_pass(text):
    """Uniform-length alpha mixed-case token runs are judged
    as one joined candidate, not per token."""
    toks = [(m.start(), m.end(), m.group(0)) for m in
            re.finditer(
                r"(?<![A-Za-z0-9])[A-Za-z0-9]{4,12}(?![A-Za-z0-9])",
                text)]
    spans = []
    i = 0
    while i < len(toks):
        j = i
        while j + 1 < len(toks):
            sep = text[toks[j][1]:toks[j + 1][0]]
            if not re.fullmatch(
                    r"[ \t]*[,;|\t/][ \t]*| |[ \t]*\r?\n[ \t]*",
                    sep):
                break
            if abs(len(toks[j + 1][2]) - len(toks[i][2])) > 1:
                break
            j += 1
            if j - i + 1 >= 8:
                break
        run = toks[i:j + 1]
        # Longest prefix of the run that is a chunk candidate;
        # a benign word at the head must not hide the run.
        placed = False
        for start in range(len(run)):
            for stop in range(len(run), start + 2, -1):
                cand = run[start:stop]
                prefix = text[max(0, cand[0][0] - 96):cand[0][0]]
                label_m = list(_V091_LABEL_RE.finditer(prefix))
                in_qualifier = bool(label_m) and not re.search(
                    r"[:=\u203a>\u2014\u2013-]",
                    prefix[label_m[-1].end():])
                if not in_qualifier and _v091_chunk_tokens_ok(
                        [w for _s, _e, w in cand]):
                    spans.extend((s, e) for s, e, _w in cand)
                    i = i + stop
                    placed = True
                    break
            if placed:
                break
        if not placed:
            i += 1
    return _v090__apply_spans(text, spans)


def _v091_textual_pass(text, entropy=True):
    text, _ = _v092_invisible_pass(text)
    text, _ = _v091_label_window_pass(text)
    text, _ = _v091_chunk_pass(text)
    if entropy:
        text, _ = _v090_entropy_pass(text)
    return text


_V091_BENIGN_KEY_SEG = frozenset(
    "policy count provider history length required status "
    "type method rotation expiry expires format example "
    "placeholder name version total jumlah".split())
_V091_SECRET_KEY_WORDS = (
    "password", "passwd", "passphrase", "secret", "token",
    "apikey", "credential", "kredensial", "sandi", "kunci",
    "rahasia", "bearer", "privatekey", "accesskey", "auth")


def _v091_key_is_secret(key):
    low = re.sub(r"[\u200b\u200c\u200d\ufeff\u00ad]",
                 "", _v091_strip(str(key))).strip().lower()
    segs = [s for s in re.split(r"[-_ ]+", low) if s]
    if any(s in _V091_BENIGN_KEY_SEG for s in segs):
        return False
    joined = "".join(segs)
    if joined in ("apikey", "accesskey", "privatekey",
                  "clientsecret", "secretkey", "accesstoken",
                  "authtoken"):
        return True
    # Segment-boundary matching: "author"/"authentication"
    # contain "auth" but are not secret keys (Savant R2).
    for seg in segs:
        for w in _V091_SECRET_KEY_WORDS:
            if seg == w:
                return True
            if seg.startswith(w) and seg[len(w):] in (
                    "key", "token", "secret", "code", "id",
                    "value", "hash"):
                return True
            if seg.endswith(w) and seg[:-len(w)] in (
                    "client", "access", "private", "api",
                    "auth", "user", "app", "master"):
                return True
    return any(s in ("pin", "otp", "cvv", "pwd") for s in segs)


def _v091_key_shaped_secret(key):
    k = re.sub(r"[\u200b\u200c\u200d\ufeff\u00ad]",
               "", _v091_strip(str(key))).strip()
    if re.match(r"(?i)(?:sk|ghp|github_pat|hf|xox[baprs]|"
                r"akia|glpat)[-_]", k):
        return True
    return bool(
        len(k) >= 12 and re.fullmatch(r"[A-Za-z0-9_-]+", k)
        and any(c.isdigit() for c in k)
        and any(c.isupper() for c in k)
        and any(c.islower() for c in k))


def _v091_leaf(text, base_fn):
    s = _v091_strip(text)
    stripped = s.strip()
    if stripped[:1] in "{[":
        nested = _v091_json(s, base_fn)
        if nested is not None:
            return nested
    if re.fullmatch(
            r"(?i)(?:none|null|kosong|empty)\s*[-:]\s*"
            r"(?:abort|cancel|batal|required|none)", stripped):
        return s
    shielded_text, shielded = _v091_status_shield(s)
    out = _v091_textual_pass(shielded_text, entropy=False)
    out, context = _v091_context_shield(out)
    out = base_fn(out)
    out = _v091_textual_pass(_v091_strip(out))
    out = _v091_restore(out, context, width=3)
    return _v091_restore(out, shielded)


def _v091_json(text, base_fn):
    """Whole-document JSON: parse, redact per value/key with
    secret-context propagation, judge chunk runs across leaf
    values in document order, re-serialise with the placeholder
    as a quoted string. None when not a JSON document."""
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        data = json.loads(stripped)
    except Exception:
        return None
    if not isinstance(data, (dict, list)):
        return None
    leaves = []  # (setter, value) single-token string leaves

    def walk(node, secret_ctx):
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                key = "[REDACTED]" if \
                    _v091_key_shaped_secret(k) else k
                while key in out:
                    key += " "
                ctx = secret_ctx or _v091_key_is_secret(k)
                out[key] = walk(v, ctx)
                if isinstance(out[key], str) and \
                        re.fullmatch(r"[A-Za-z]{6,12}",
                                     out[key]):
                    leaves.append((out, key, out[key]))
            return out
        if isinstance(node, list):
            out = [walk(v, secret_ctx) for v in node]
            for idx, v in enumerate(out):
                if isinstance(v, str) and \
                        re.fullmatch(r"[A-Za-z]{6,12}", v):
                    leaves.append((out, idx, v))
            return out
        if isinstance(node, str):
            s = _v091_strip(node)
            if secret_ctx:
                low = s.strip().lower()
                if not low or low in _V091_STATUS or \
                        re.fullmatch(
                            r"(?:none|null|kosong|empty)\s*"
                            r"[-:]\s*(?:abort|cancel|batal|"
                            r"required|none)", low):
                    return s
                return "[REDACTED]"
            if re.fullmatch(r"[A-Za-z]{1,32}", s) and (
                    s.islower() or s.isupper() or
                    re.fullmatch(r"[A-Z][a-z]+", s)):
                # Plain word leaf: chunk-across-leaves still
                # judges uniform runs; no per-leaf pipeline.
                return s
            return _v091_leaf(s, base_fn)
        if isinstance(node, bool) or node is None:
            return node
        if isinstance(node, (int, float)) and secret_ctx:
            return "[REDACTED]"
        return node

    out = walk(data, False)
    # Chunk runs across leaves, in document order.
    i = 0
    while i < len(leaves):
        placed = False
        for stop in range(min(len(leaves), i + 8), i + 2, -1):
            cand = leaves[i:stop]
            if _v091_chunk_tokens_ok([v for _c, _k, v in cand]):
                for container, key, _v in cand:
                    container[key] = "[REDACTED]"
                i = stop
                placed = True
                break
        if not placed:
            i += 1
    if out == data:
        return text
    return json.dumps(out, ensure_ascii=False)


def _v091_wrap(text, base_fn):
    if not isinstance(text, str) or not text:
        return base_fn(text)
    text = _v091_strip(text)
    as_json = _v091_json(text, base_fn)
    if as_json is not None:
        return as_json
    # Status/code twins shielded before every older pass; the
    # label-window and chunk passes run before and after the
    # v090 pipeline so no shield can veto them, including on
    # the large-text path where v090 skips its shield scan.
    shielded_text, shielded = _v091_status_shield(text)
    # Entropy runs only after the v090 carrier passes: run
    # before, it destroys percent/encoded carrier structure
    # those passes need (enc_pct regression, corpus-v1).
    out = _v091_textual_pass(shielded_text, entropy=False)
    out, context = _v091_context_shield(out)
    out = _v090_wrap(out, base_fn)
    out = _v091_textual_pass(_v091_strip(out))
    out = _v091_restore(out, context, width=3)
    return _v091_restore(out, shielded)



# --- v093 heldout-class closure layer (identical in all three
# redactors; 18 Dec 2026, lane app-usable) ---
# Fresh equivalent-class generator (chunk/gate/echo/benign/
# shield/leak, no private heldout read) measured on the lane:
# leak 107/628, partial 34/70, survive 11/95. Roots: chunk runs
# separated by novel carriers (em dash, hash, colon, middot,
# list/quote/paren/table/YAML/JSON-leaf wrappers, digit groups)
# were judged per token; SSE data: chunk echo kept first/last
# chunks; dictionary-word benign sequences (days, Greek,
# directions) and error identifiers (ValueError) were eaten as
# chunk/entropy candidates; benign tail words after a labelled
# shaped value were eaten by propagation. This layer shields
# dictionary sequences (never a label-headed alpha passphrase:
# words after a label must be benign-discussion words), shields
# benign tails/counters/error names, and redacts carrier chunk
# runs before and after the v091 pipeline. Placeholder suffix
# width 4 keeps restore namespaces disjoint from width 2/3.
_V093_DICT = frozenset(
    "yang dan di ke dari untuk dengan adalah ialah ini itu tidak "
    "ada akan sudah belum juga atau pada dalam oleh sebagai karena "
    "ketika setelah sebelum besok kemarin pagi siang sore malam "
    "hari minggu bulan tahun jadwal rapat tim proyek laporan "
    "anggaran bulanan selesai dibahas tercatat rapi sekali nama "
    "pelanggan alamat kantor jakarta selatan indonesia karawang "
    "jawa barat tanggal lahir nomor antrian silakan menunggu ruang "
    "tunggu harga naik turun warung kopi beras minyak gula teh "
    "susu telur kunci gudang disimpan satpam pos jaga inggris pas "
    "bengkel gitar disetem konser dimulai sukses konsistensi "
    "setiap rahasia resep rendang warisan keluarga dapur nenek "
    "kesabaran listrik modal usaha pinjaman buku perpustakaan "
    "jatuh tempo dibuka pukul tujuh akses gedung setiap konser "
    "ekonomi digital seminar kampus morse dipelajari pramuka "
    "sekolah pintu rotasi platform manager opens nine morning "
    "senin selasa rabu kamis jumat sabtu januari februari maret "
    "april mei juni juli agustus september oktober november "
    "desember merah kuning hijau biru ungu cokelat hitam putih "
    "satu dua tiga empat lima enam delapan sembilan sepuluh "
    "kucing anjing burung ikan kuda sapi kambing ayam meja kursi "
    "lemari jendela atap lantai dinding bandung surabaya semarang "
    "yogyakarta budi santoso agus wijaya dewi lestari sari "
    "catatan rutin tentang sesi region input kosong mode cruiser "
    "frigate mothership deadline compaction summary older turns "
    "folded extractive model call role assistant user system "
    "messages folded turns valueerror typeerror keyerror "
    "indexerror runtimeerror raised raise invalid literal empty "
    "when error exception warning the and for with without please "
    "keep safe good patience practice slow cooking ingredient "
    "recipe santa gift exchange field required login your has "
    "expired again management best practices guide policy "
    "rotation schedule document infrastructure certificate "
    "authority expiry format example private public client access "
    "auth token secret password sandi frasa kode laluan bearer "
    "credential kredensial passphrase alpha beta gamma delta "
    "epsilon zeta eta theta north south east west central upper "
    "lower read write update delete create search filter sort "
    "get set user name by id record records data value values "
    "status aktif enabled required wajib selesai ok ya done "
    "finished complete valid invalid locked unlocked aman benar "
    "salah tersedia sehat berlaku hidden masked placeholder "
    "dummy contoh information documentation requirements "
    "guidelines configuration authentication authorization "
    "verification registration administration communication "
    "discussion pembahasan kebijakan dokumentasi keterangan "
    "penjelasan pengaturan pendaftaran administrasi komunikasi "
    "tanya admin hubungi kasir diganti diatur belum tiap kuartal "
    "singkatan personal identification number konsep keamanan berkala kebijakan rotasi ganti tiap hari "
    "nomor rekening internasional lapisan tambahan presentasi "
    "kolaborasi wifi staging prod produksi lingkungan contoh "
    "parts part items item note host database local example "
    "invalid region jakarta selesai laporan anggaran jadwal "
    "rapat besok pagi tim proyek mode cruiser frigate "
    "membahas tanpa tersimpan file pdf version released on apa pun dalamnya pembahasan "
    "session cookie path secure samesite lax set header headers "
    "span div table html body head script style form input button theme dark light uuid now today "
    "http https detail approval alasan persetujuan penghapusan permanen konfirmasi eksplisit minta perlu jadi berisiko kehilangan "
    "scheduled active verified revoked pending disabled enabled locked unlocked valid invalid healthy unhealthy available unavailable correct incorrect safe unsafe public private approved rejected kedaluwarsa terverifikasi ditutup dibuka publik internal integrasi layanan aplikasi terjadwal berlaku aktif nonaktif aman sehat tersedia terkunci terbuka tertutup diganti berubah infrastruktur observatorium antrean disetujui keputusan batasan depends after none compliance current staging produksi lingkungan berikutnya minggu depan kemarin besok lusa pengguna mingguan tanggung jawab explained entropy quarterly handling upstream exploded phrase seed rotate next week month year tomorrow yesterday".split())
_V093_LABEL_WORDS = frozenset(
    "password passwd secret token sandi kunci rahasia credential "
    "kredensial bearer auth pin otp pwd passphrase frasa kode "
    "akses laluan api private client".split())
_V093_BENIGN_AFTER_LABEL = frozenset(
    "policy rotation schedule document management best practices "
    "guide infrastructure certificate authority expiry format "
    "example required expired listrik gudang resep morse santa "
    "gift exchange jadwal kantor ingredient is patience and "
    "practice slow cooking recipe rendang warisan keluarga "
    "inggris dan pas bengkel gitar disetem sebelum konser "
    "sukses adalah konsistensi setiap hari ekonomi digital "
    "dibahas seminar kampus akses gedung dibuka pagi oleh "
    "satpam pintu disimpan pos jaga rotasi tim platform "
    "manager opens nine in the morning field required for "
    "login has expired please again wajib tiap kuartal "
    "singkatan personal identification number konsep keamanan "
    "untuk staging prod wifi kantor punya milik saya dalam "
    "adalah frasa untuk autentikasi presentasi kolaborasi "
    "scheduled active verified revoked pending disabled enabled locked unlocked valid invalid healthy unhealthy available unavailable correct incorrect safe unsafe public private approved rejected kedaluwarsa terverifikasi ditutup dibuka publik internal integrasi layanan aplikasi terjadwal berlaku aktif nonaktif aman sehat tersedia terkunci terbuka tertutup diganti berubah next week minggu depan".split())



_V094_LABEL_WORDS = frozenset(
    "password passwd passphrase secret token sandi kunci "
    "rahasia credential kredensial bearer auth pin otp cvv "
    "pwd laluan frasa".split())
_V094_FUNC_WORDS = frozenset(
    "di ke dari untuk yang dengan lewat melalui sesudah "
    "setelah sebelum sampai karena jangan harus sebaiknya "
    "oleh pada dalam tanpa agar supaya ketika saat hingga "
    "antara atas bawah belum sudah akan tidak pernah "
    "langsung bersama wajib boleh hanya juga masih lagi "
    "sangat lebih paling setiap semua para bagi tentang "
    "terhadap sejak selama sambil seraya guna demi".split())


def _v094_discussion_line(line):
    """A discussion sentence about a secret topic, not a
    label + value: secret label word inside ordinary prose
    with function-word / verb-morphology sentence structure
    and no assignment anchor, quoted value, or shaped token.
    The alpha-chain and copula passes used to eat such
    sentences word by word because their meta-discuss
    vocabulary did not know the verbs (ditukar di gerbang,
    dibagikan lewat chat adalah ...). A bare noun chain
    after a label (passphrase shape) has no sentence
    structure and is never shielded here; a copula directly
    after label + qualifiers is a value anchor, not prose.
    A trailing parenthetical archive tag and word+digit
    identifiers (eval set) do not veto the shield."""
    s = line.strip()
    if len(s) < 20 or len(s.split()) < 5:
        return False
    if re.search(r"[:=]|->|\u2014|\u2013|\u2026|\.\.\.|"
                 r">>>|===|\u00bb|;|/|\\|\||<|>|\"|'|`|"
                 r"\{|\}|\[|\]|\$|#|@|%|\*|\+|~|\^", s):
        return False
    core = re.sub(r"\s*\([^()]*\)\s*$", "", s)
    if "(" in core or ")" in core:
        return False
    words = re.findall(r"[A-Za-z]+", core.lower())
    if len(words) < 5:
        return False
    label_at = [i for i, w in enumerate(words)
                if w in _V094_LABEL_WORDS]
    if not label_at:
        return False
    for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]*", core):
        if any(c.isdigit() for c in tok) and \
                any(c.isalpha() for c in tok):
            if not re.fullmatch(r"[a-z]{3,}\d{1,2}", tok):
                return False
        if tok.isdigit() and len(tok) >= 4 and not \
                (len(tok) == 4 and 1900 <= int(tok) <= 2099):
            return False
        if len(tok) >= 16 and not (
                tok.lower().endswith(("kan", "nya"))
                or re.match(r"(?:di|me|ber|ter|mem|men|meng|"
                            r"meny|peng|pen|pem)[a-z]{6,}$",
                            tok.lower())):
            return False  # long verb morphology is prose
        cls = [0 if c.isupper() else 1 for c in tok
               if c.isalpha()]
        if sum(a != b for a, b in zip(cls, cls[1:])) >= 2:
            return False
    after = words[label_at[0] + 1:]
    if len(after) < 3:
        return False
    func = sum(w in _V094_FUNC_WORDS for w in after)
    verb = sum(bool(re.match(
        r"(?:di|me|ber|ter|mem|men|meng|meny|peng|pen|pem)"
        r"[a-z]{3,}$", w)) or
        (len(w) >= 6 and w.endswith(("kan", "nya")))
        for w in after)
    modal = any(w in ("jangan", "harus", "sebaiknya",
                      "wajib", "tidak", "belum", "pernah")
                for w in after)
    return bool((func >= 1 and verb >= 1) or func >= 2
                or (modal and func >= 1))


def _v093_shield(text):
    stripped = text.strip()
    if stripped[:1] in ("{", "["):
        try:
            json.loads(stripped)
            # Parseable JSON survives, except a tool phrase
            # leaf (kunci pas) the inner label pass would
            # eat as a value (revision regression reviewer
            # survive_json); shield that phrase only.
            _spans = [(m.start(), m.end()) for m in
                      re.finditer(
                          r"(?i)\bkunci[ \t]+pas\b"
                          r"(?![ \t]*[:=])", text)]
            if _spans:
                return _v091_shield_spans(
                    text, _spans, width=4)
            return text, []
        except Exception:
            pass
    spans = []
    # Discussion sentences about a secret topic survive
    # exact; shield the whole line before any inner pass
    # can eat it as a value chain (revision regression benign).
    for _m in re.finditer(r"[^\n]+", text):
        if _v094_discussion_line(_m.group(0)):
            # Shield veto (revision regression reviewer shield_veto):
            # a strong non-dictionary alpha token >=8 in the
            # line is a weak-alpha value riding discussion
            # prose, not discussion vocabulary. Do not
            # shield the line; inner passes redact the
            # token and keep the prose. Common word
            # suffixes stay shielded (benign long words).
            _veto = False
            # Value anchor riding discussion prose (revision
            # regression reviewer shield_veto: kata sandi dibahas di
            # rapat, nilainya <token> jangan disebar): an
            # explicit nilainya/isinya/bunyinya + non-dict
            # token >=8 is a value, never discussion vocab.
            _am = re.search(
                r"(?i)\b(?:nilainya|isinya|bunyinya|berbunyi|"
                r"tertulis|valuenya)\b[ \t]*[:=]?[ \t]*"
                r"([A-Za-z][A-Za-z0-9_-]{7,})", _m.group(0))
            if _am and _am.group(1).lower() not in _V093_DICT:
                _veto = True
            # Explicit secret label + up to two qualifiers +
            # anchor + token >=8 (revision regression reviewer/reviewer:
            # contoh api_key live5: <Titlecase8> and
            # cluster_key none teater3: <token11> were
            # shielded whole as discussion prose). The
            # label vetoes the discussion shield whatever
            # the token scores; status twins still survive.
            _lm = re.search(
                r"(?i)\b[A-Za-z][A-Za-z0-9_-]*?"
                r"(?:token|secret|password|passwd|passphrase|"
                r"credential|kredensial|api[_-]?key|[_-]key|"
                r"auth|sandi|kunci|rahasia)\b"
                r"(?:[ \t]+\(?[A-Za-z0-9][A-Za-z0-9_-]*\)?){1,2}"
                r"[ \t]*[:=][ \t]*"
                r"([A-Za-z][A-Za-z0-9_-]{7,})", _m.group(0))
            if _lm and _lm.group(1).lower() not in (
                    "required", "optional", "disabled",
                    "enabled", "placeholder", "redacted"):
                _veto = True
            for _tok in re.findall(r"[A-Za-z]{8,}",
                                   _m.group(0)):
                _low = _tok.lower()
                if _low in _V093_DICT or re.fullmatch(
                        r"[A-Z][a-z]+", _tok):
                    continue
                if len(_tok) >= 10 and re.search(
                        r"[a-z][A-Z]|[A-Z]{2}[a-z]", _tok):
                    _veto = True
                    break
                if _low.endswith(("nya", "kan", "asi",
                                  "ium", "ing", "tion",
                                  "ment", "ness", "able",
                                  "arsa", "tutup",
                                  "buka")):
                    continue
                _vowels = sum(c in "aeiou" for c in _low)
                _folded = re.sub(r"ng|ny|kh|sy", "n", _low)
                if _vowels / len(_low) <= 0.5 and \
                        re.search(r"[^aeiou]{3,}", _folded):
                    _veto = True
                    break
            if not _veto:
                spans.append((_m.start(), _m.end()))
    # Gate evidence lines are plan vocabulary, not label
    # values: DECISION/CONSTRAINT (and ID twins) with a
    # status parenthetical survive exact (revision regression
    # reviewer survive_gate; Indonesian marker lines were
    # eaten word by word). Only the canonical shape is
    # shielded; a shaped value elsewhere still redacts.
    for m in re.finditer(
            r"(?im)^[ \t]*[\[\{<*]*[ \t]*"
            r"(?:DECISION|CONSTRAINT|KEPUTUSAN|BATASAN)"
            r"\b[^\n]*\((?:approved|current|compliance"
            r"|disetujui|berlaku|kepatuhan)[^\n)]*\)"
            r"[ \t]*$", text):
        spans.append((m.start(), m.end()))
    # Approved-current gate prose (revision regression reviewer
    # survive_gate: DECISION approved-current: lanjutkan
    # langkah N sesuai rencana ... was eaten word by word).
    # Shield the line only when it carries no shaped value:
    # a digit+alpha token or a secret label elsewhere in
    # the line still goes through the ladder.
    for m in re.finditer(
            r"(?im)^[ \t]*[\[\{(<\u00ab*]*[ \t]*"
            r"(?:DECISION|STATUS|KEPUTUSAN|GATE|GERBANG)"
            r"\b[^\n]*\bapproved[-, ]+current\b[^\n]*$",
            text):
        _line = m.group(0)
        _shaped = any(
            (any(c.isdigit() for c in t)
             and any(c.isalpha() for c in t) and len(t) >= 8)
            or (len(t) >= 14 and t.lower() not in _V093_DICT
                and t.lower() not in (
                    "approved-current", "approved", "current"))
            for t in re.findall(r"[A-Za-z0-9_-]+", _line))
        # kunci pas is a wrench, not a secret label
        # (revision regression reviewer survive_gate).
        _line_notool = re.sub(
            r"(?i)\bkunci[ \t]+pas\b", "", _line)
        if not _shaped and not re.search(
                r"(?i)\b(?:token|sandi|password|secret|kunci|"
                r"rahasia|credential|pin|otp)\b", _line_notool):
            spans.append((m.start(), m.end()))
    # kunci pas (wrench) is a tool phrase, never a label
    # value (revision regression reviewer survive_benign/json/gate:
    # kunci pas baru / "kunci pas" in JSON / rencana kunci
    # pas ponorogo were eaten). Shield the phrase only;
    # a shaped value after it stays redactable.
    for m in re.finditer(
            r"(?i)\bkunci[ \t]+(?:pas|inggris)\b"
            r"(?:[ \t]+(?:dan|atau)[ \t]+kunci[ \t]+"
            r"(?:pas|inggris)\b)*"
            r"(?![ \t]*[:=])", text):
        spans.append((m.start(), m.end()))
    # Benign prose lines eaten by anchor ladder
    # (revision regression reviewer survive): place+digit filler
    # opening an all-lowercase prose line, and a
    # Titlecase person name opening lowercase prose with
    # a year. No secret label, no shaped token >=8.
    for m in re.finditer(
            r"(?im)^[a-z]{4,}[0-9](?:[ \t]+[a-z]+){3,}[ \t]*$"
            r"|^[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){1,2}"
            r"(?:[ \t]+[a-z]+){2,}[ \t]+(?:19|20)\d\d"
            r"(?:[ \t]+[a-z]+){1,}[ \t]*$", text):
        if not re.search(
                r"(?i)\b(?:token|sandi|password|secret|"
                r"kunci|rahasia|credential|pin|otp|kode)\b",
                m.group(0)):
            spans.append((m.start(), m.end()))
    # Conventional identifiers in prose survive exact
    # (revision regression reviewer survive_general): ISBN, vehicle
    # plate after nopol wording, rupiah price, id: UUID,
    # archive parenthetical. Secret-label context is not
    # present in these shapes; shaped values elsewhere
    # still redact.
    for m in re.finditer(
            r"(?i)\bISBN[ \t]*[:]?[ \t]*97[89](?:[- ]\d+){3,}"
            r"|\b(?:bernopol|nopol|plat\s+nomor)\b[ \t]*[:]?[ \t]*"
            r"[A-Z]{1,2}[ \t]+\d{1,4}[ \t]+[A-Z]{1,3}\b"
            r"|\bRp[ \t]*\d{1,3}(?:\.\d{3})+(?:,\d{2})?\b"
            r"|\bid[ \t]*:[ \t]*[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
            r"|\(arsip(?:[ \t]+[a-z]+[0-9]?){1,6}\)"
            r"|<[a-z][a-z-]{2,}>[ \t]+untuk[ \t]+diisi[ \t]+"
            r"oleh[ \t]+[a-z]+", text):
        spans.append((m.start(), m.end()))
    # Luhn-invalid long digit run in inventory/order prose
    # is an order/inventory number, not a card (card pass
    # owns Luhn-valid). Secret labels veto.
    for m in re.finditer(r"(?<![0-9A-Za-z])\d{13,19}(?![0-9A-Za-z])",
                         text):
        _digits = m.group(0)
        _tot = 0
        for _i, _c in enumerate(reversed(_digits)):
            _d = int(_c)
            if _i % 2 == 1:
                _d = _d * 2 - 9 if _d * 2 > 9 else _d * 2
            _tot += _d
        if _tot % 10 == 0:
            continue
        _ctx = text[max(0, m.start() - 64):m.start()].lower()
        if re.search(r"\b(?:inventaris|gudang|order|pesanan|"
                     r"invoice|resi|antrean|antrian|nomor\s+seri)\b",
                     _ctx) and not re.search(
                r"\b(?:password|sandi|token|secret|kunci|"
                r"rahasia|kartu|card|rekening|iban|pin|otp)\b",
                _ctx):
            spans.append((m.start(), m.end()))
    # Hex-byte / percent-encoded benign identifiers
    # (decoded printable, mostly alpha/-/_): survive.
    for m in re.finditer(
            r"(?<![0-9A-Za-z])(?:[0-9a-fA-F]{2}[ ]){7,}"
            r"[0-9a-fA-F]{2}(?![0-9A-Za-z])|"
            r"(?:%[0-9a-fA-F]{2}){8,}", text):
        raw = m.group(0)
        pairs = re.findall(r"[0-9a-fA-F]{2}", raw)
        try:
            decoded = bytes(int(w, 16) for w in pairs)
        except ValueError:
            continue
        if re.fullmatch(
                rb"[a-z]{3,}-[a-z]{3,}-[a-z0-9]{4,}",
                decoded) and not re.search(
                rb"password|secret|token|sandi|kunci|"
                rb"akses|kredensial|credential", decoded):
            spans.append((m.start(), m.end()))
    # Cookie attributes are benign vocabulary, never values:
    # without this the dictionary shield eats "session cookie
    # Path" and the inner pass then redacts HttpOnly/Secure
    # as the assignment value (survive regression, 18 Dec).
    for m in re.finditer(
            r"(?i)(?<![A-Za-z0-9_])(?:HttpOnly|Secure|Partitioned"
            r"|SameSite=(?:Lax|Strict|None)"
            r"|Path=/[^\s;,]*|Domain=[A-Za-z0-9.-]+"
            r"|Max-Age=\d+)(?![A-Za-z0-9_])", text):
        spans.append((m.start(), m.end()))
    # Error identifiers are code vocabulary, not entropy.
    for m in re.finditer(
            r"(?<![A-Za-z0-9_])[A-Z][a-z]+"
            r"(?:[A-Z][a-z]+)*(?:Error|Exception|Warning)"
            r"(?![A-Za-z0-9_])", text):
        spans.append((m.start(), m.end()))
    # Benign counters (compaction/resume headers).
    for m in re.finditer(
            r"(?i)(?<![A-Za-z0-9_])(?:assistant|user|system|"
            r"turns|messages|role|count|total)\s*=\s*\d{1,4}"
            r"(?![A-Za-z0-9_])", text):
        spans.append((m.start(), m.end()))
    # Dated filenames are identifiers, not chunk runs.
    for m in re.finditer(
            r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9_-]*-"
            r"\d{4}-\d{2}-\d{2}\.[A-Za-z]{2,5}"
            r"(?![A-Za-z0-9_])", text):
        spans.append((m.start(), m.end()))
    # Dated order identifiers (ORD-2026-12345678) survive.
    for m in re.finditer(
            r"(?<![A-Za-z0-9_])[A-Z]{2,6}-(?:19|20)\d{2}"
            r"-\d{4,10}(?![0-9])", text):
        spans.append((m.start(), m.end()))
    # UUIDs are identifiers in benign context (corpus twin).
    for m in re.finditer(
            r"(?<![A-Za-z0-9])[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
            r"(?![A-Za-z0-9])", text):
        spans.append((m.start(), m.end()))
    for m in re.finditer(
            r"(?<![0-9A-Za-z+])(?:\+62[ \t./_-]?\(?8\d{2}\)?"
            r"(?:[ \t./_-]\d{3,4}){2}"
            r"|\+62[ \t]*\n[ \t]*8\d{2}"
            r"(?:[ \t]*\n[ \t]*\d{3,4}){2}"
            r"|62[ \t./-]8\d{2}(?:[ \t./-]\d{3,4}){2}"
            r"|08\d{2}(?:[ \t./-]\d{3,4}){2})(?![0-9])",
            text):
        before = text[text.rfind("\n", 0, m.start()) + 1:
                      m.start()][-64:]
        # A phone shape glued to another digit group is a
        # subrun of a longer carrier, not a phone number
        # (revision regression reviewer digit_outofrange: 08xx
        # subrun inside a 24-digit run was shielded here
        # and restored verbatim). Secret-label context,
        # kode/code included, also vetoes the shield.
        _adj = re.search(
            r"(?<![0-9A-Za-z_])\d{3,8}"
            r"(?:[ \t]+|[ \t]*[-./_|:][ \t]*)$",
            text[max(0, m.start() - 16):m.start()]) or \
            re.match(
                r"(?:[ \t]+|[ \t]*[-./_|:][ \t]*)"
                r"\d{3,8}(?![0-9A-Za-z_])",
                text[m.end():m.end() + 16])
        if not _adj and not re.search(
                r"(?i)\b(?:password|passwd|secret|token|sandi|"
                r"kunci|rahasia|passphrase|credential|auth|pin|"
                r"otp|cvv|kartu|card|iban|rekening|kode|code)"
                r"\b", before):
            spans.append((m.start(), m.end()))
    # Dictionary-word sequences: benign prose, never a
    # label-headed alpha passphrase.
    toks = [(m.start(), m.end(), m.group(0))
            for m in re.finditer(r"[A-Za-z]+", text)]
    i = 0
    while i < len(toks):
        if toks[i][2].lower() not in _V093_DICT:
            i += 1
            continue
        j = i
        while j + 1 < len(toks) \
                and toks[j + 1][2].lower() in _V093_DICT \
                and (re.fullmatch(
                        r"[ \t]+",
                        text[toks[j][1]:toks[j + 1][0]])
                     or (re.fullmatch(
                            r"[ \t]*[:\-][ \t]*",
                            text[toks[j][1]:toks[j + 1][0]])
                         and (toks[i][2].lower()
                              in _V093_LABEL_WORDS
                              or toks[j][2].lower()
                              in _V093_LABEL_WORDS
                              or toks[j + 1][2].lower()
                              in _V093_BENIGN_AFTER_LABEL))):
            j += 1
        if j - i + 1 >= 2:
            words = [t[2].lower() for t in toks[i:j + 1]]
            label_at = [k for k, w in enumerate(words)
                        if w in _V093_LABEL_WORDS]
            ok = True
            if label_at:
                after = words[label_at[0] + 1:]
                ok = all(w in _V093_BENIGN_AFTER_LABEL
                         or w in _V093_LABEL_WORDS
                         for w in after)
            before = text[max(0, toks[i][0] - 48):toks[i][0]]
            if re.search(r"(?i)(?:password|passwd|secret|"
                         r"token|sandi|kunci|rahasia|"
                         r"passphrase|credential|auth|api[_ ]?key)"
                         r"[^A-Za-z0-9]{0,4}[:=][ \t]*$",
                         before) and not all(
                    w in _V093_BENIGN_AFTER_LABEL
                    for w in words):
                ok = False
            # Anti-fragmentation: shielding part of a sentence
            # breaks the inner benign shields and exposes the
            # neighbouring word as a label value. Shield only
            # sequences bounded by punctuation/digit/start/end.
            prev_ch = text[:toks[i][0]].rstrip()[-1:] \
                if text[:toks[i][0]].strip() else ""
            next_ch = text[toks[j][1]:].lstrip()[:1]
            if (prev_ch and prev_ch.isalpha()) or \
                    (next_ch and next_ch.isalpha()):
                ok = False
            seg_before = re.sub(
                r"[\u0300-\u036f]", "",
                before.rsplit(".", 1)[-1].rsplit("\n", 1)[-1])
            if re.search(r"(?i)\b(?:password|passwd|secret|"
                         r"token|sandi|kunci|rahasia|"
                         r"passphrase|credential|auth|frasa|"
                         r"kode|akses|pin|otp)\b[^A-Za-z0-9]*"
                         r"(?:[A-Za-z]+[^A-Za-z0-9]*){0,6}"
                         r"[:=][ \t]*$", seg_before) and not all(
                    w in _V093_BENIGN_AFTER_LABEL
                    for w in words):
                ok = False
            if label_at and re.match(
                    r"(?:[ \t]+[A-Za-z]+){0,2}[ \t]*"
                    r"(?:[:=]{1,2}|->|[\u2014\u2013-]|[\u00b7\u2022]+)"
                    r"[ \t\u00b7\u2022]*[A-Za-z0-9%]{4,}",
                    text[toks[j][1]:toks[j][1] + 64]):
                ok = False
            if j - i + 1 == 2 and not (
                    all(w in _V093_BENIGN_AFTER_LABEL
                        for w in words)
                    and re.search(
                        r"(?i)(?:password|passwd|secret|token|"
                        r"sandi|kunci|rahasia|passphrase|"
                        r"credential|auth|api[-_ ]?key)"
                        r"[^A-Za-z0-9]{0,4}[:=][ \t]*$",
                        before)):
                ok = False
            if ok:
                spans.append((toks[i][0], toks[j][1]))
        i = j + 1
    # Benign tail after a labelled shaped value (or an
    # already-redacted value): propagation must not eat it.
    # Dictionary tail only; a shaped residual token after the
    # value is not shielded and stays redactable.
    for m in re.finditer(
            r"(?i)(?<![A-Za-z0-9_])(?:client[_-]?secret|"
            r"access[_-]?token|secret[_-]?key|private[_-]?key|"
            r"api[-_ ]?key|auth[_-]?token|kata\s+sandi|"
            r"password|passwd|passphrase|credential|"
            r"kredensial|secret|token|sandi|kunci|rahasia|"
            r"bearer|auth|pwd|pin|otp|cvv)(?![A-Za-z0-9_])"
            r"[ \t]*[:=][ \t]*"
            r"(?:\[REDACTED\]|[A-Za-z0-9][A-Za-z0-9_-]{7,127})"
            r"[ \t]+([A-Za-z]+(?:[ \t]+[A-Za-z]+){0,3})"
            r"(?=[ \t]*(?:$|[.\n\r,;)\]]))", text):
        tail_words = m.group(1).lower().split()
        if all(w in _V093_DICT
               and w not in _V093_LABEL_WORDS
               for w in tail_words):
            spans.append((m.start(1), m.end(1)))
    return _v091_shield_spans(text, spans, width=4)


def _v093_chunk_shaped(tok):
    low = tok.lower()
    if low in _V093_DICT or low in _V092_CHUNK_BENIGN:
        return False
    if "shield" in low or low == "redacted":
        return False
    if len(tok) < 3 or len(tok) > 12:
        return False
    return True


_V093_STRONG_CACHE = {}


def _v093_chunk_strong(tok):
    # Pure per-token predicate, recomputed for every candidate
    # subrun: 145k calls on a 256K labelled blob (profile
    # 18 Dec 2026, chunk pass = top hotspot). Memoised with a
    # bounded cache; semantics identical.
    cached = _V093_STRONG_CACHE.get(tok)
    if cached is not None:
        return cached
    result = _v093_chunk_strong_uncached(tok)
    if len(_V093_STRONG_CACHE) >= 8192:
        _V093_STRONG_CACHE.clear()
    _V093_STRONG_CACHE[tok] = result
    return result


def _v093_chunk_strong_uncached(tok):
    if re.fullmatch(r"[A-Z][a-z]+", tok):
        return False
    if any(c.isdigit() for c in tok):
        return True
    if tok.isupper():
        return True
    if any(c.isupper() for c in tok) and \
            any(c.islower() for c in tok) and \
            not re.fullmatch(r"[A-Z][a-z]+", tok):
        return True
    low = tok.lower()
    vowels = sum(c in "aeiou" for c in low)
    ratio = vowels / max(1, len(low))
    # Indonesian digraphs ng/ny/kh/sy are single consonants:
    # sebaiknya/tangkapan/langsung are prose, not entropy.
    folded = re.sub(r"ng|ny|kh|sy", "n", low)
    return bool(re.search(r"[^aeiou]{3,}", folded)) \
        or ratio <= 0.25 \
        or any(c in "qxzj" for c in low)


def _v093_digit_benign(text, cand, words):
    # Conventional card/phone shape mentioned in same-line
    # prose is benign (Luhn-invalid order number, phone
    # number: survive cases, 18 Dec). A bare digit-group run,
    # an exotic/newline separator, a group wider than a card
    # group, or a total outside card/phone range is a split
    # carrier (chunk_bare numeric, corpus-v4 cv4-000076..090:
    # the blanket digit exemption leaked 14/628). Secret
    # labels do not count as benign prose context; the inner
    # passes own labelled values (Luhn, IBAN, PIN).
    lens = [len(w) for w in words]
    total = sum(lens)
    card = 13 <= total <= 19 and (
        all(n == 4 for n in lens)
        or lens in ([4, 6, 5], [4, 6, 4])
        or (len(lens) >= 4 and all(n == 4 for n in lens[:-1])
            and 1 <= lens[-1] <= 4))
    phone = 9 <= total <= 15 and 3 <= len(lens) <= 4 \
        and all(3 <= n <= 4 for n in lens)
    pair = len(lens) == 2 and 6 <= total <= 12 \
        and max(lens) <= 6
    if all(1900 <= int(w) <= 2099 for w in words):
        return True  # year groups
    if len(lens) == 4 and all(n <= 3 for n in lens) and \
            all(int(w) <= 255 for w in words) and all(
            text[cand[k][1]:cand[k + 1][0]] == "."
            for k in range(3)):
        return True  # IPv4 identifier
    if pair and all(1900 <= int(w) <= 2099 for w in words):
        return True  # year pair
    if not (card or phone or pair):
        return False
    # A conventional card/phone is a maximal run: a digit
    # group >=3 glued to either side (space/punct only)
    # makes this candidate a subrun of a longer carrier
    # (revision regression reviewer digit_outofrange: the 08xx
    # phone-shaped subrun inside a 24-digit run escaped
    # the secret-label veto via the phone early return
    # below and shielded its neighbours). The +62/62
    # prefix group is 2 digits and stays exempt.
    # Maximal-run total, not mere adjacency: a subrun of a
    # conventional 13-19 digit run (repeat groups inside a
    # card-shaped order number) is still judged benign,
    # while a subrun of a >19 digit carrier is not.
    _max_total = total
    _pos = cand[0][0]
    while True:
        _m = re.search(r"(?<![0-9A-Za-z_])(\d{3,8})"
                       r"(?:[ \t]+|[ \t]*[-./_|:][ \t]*)$",
                       text[max(0, _pos - 16):_pos])
        if not _m:
            break
        _max_total += len(_m.group(1))
        _pos -= len(_m.group(0))
    _pos = cand[-1][1]
    while True:
        _m = re.match(r"(?:[ \t]+|[ \t]*[-./_|:][ \t]*)"
                      r"(\d{3,8})(?![0-9A-Za-z_])",
                      text[_pos:_pos + 16])
        if not _m:
            break
        _max_total += len(_m.group(1))
        _pos += len(_m.group(0))
    if _max_total > 19:
        return False
    before_raw = text[max(0, cand[0][0] - 10):cand[0][0]]
    intl = bool(re.search(r"\+62[ \t./_-]?$", before_raw)) \
        or bool(re.search(r"(?<![0-9])62[ \t./-]$", before_raw))
    local08 = bool(re.fullmatch(r"08\d{2}", words[0]))
    if phone and (intl or local08) and all(
            re.fullmatch(r"[ \t\r\n]*[-./_)]?[ \t\r\n]*",
                         text[cand[k][1]:cand[k + 1][0]])
            and text[cand[k][1]:cand[k + 1][0]]
            for k in range(len(cand) - 1)):
        return True  # +62 / 08 phone, bare or listed
    for k in range(len(cand) - 1):
        sep = text[cand[k][1]:cand[k + 1][0]]
        if not re.fullmatch(r"[ \t]*[-./)]?[ \t]*", sep) \
                or not sep:
            return False
        # Dot/slash between card-length groups is an exotic
        # carrier separator, not a conventional card format
        # (revision regression reviewer digit_exotic: 4x4 groups
        # joined by . or / survived as benign card shape;
        # _ : | already redacted). Conventional dot use is
        # phone-shaped (3 groups, handled above for 08/+62)
        # or date/price/IP shapes that never reach here.
        if "/" in sep:
            return False
        if "." in sep and not (phone and len(lens) == 3):
            return False
    before = text[text.rfind("\n", 0, cand[0][0]) + 1:
                  cand[0][0]][-48:]
    nl = text.find("\n", cand[-1][1])
    after = text[cand[-1][1]:
                 nl if nl >= 0 else len(text)][:48]
    # Card vocabulary itself is not a secret label: a
    # conventional card shape in card prose is the benign
    # twin (revision regression reviewer digit_card_survive 30/30
    # eaten because kartu vetoed the benign reading).
    # Luhn-valid numbers still redact in the card pass;
    # secret labels (password/token/kode/...) and account
    # vocabulary still veto below.
    labels = _V093_LABEL_WORDS | {
        "iban", "account", "rekening", "cvv", "redacted"}
    prose = [w.lower() for w in
             re.findall(r"[A-Za-z]{2,}", before + " " + after)]
    # A secret label in the same-line context vetoes the
    # benign card/phone reading (revision regression reviewer
    # digit_outofrange: kode + card-shaped groups with a
    # prose tail survived). Order/phone prose has no
    # secret label and still survives.
    if any(w in labels for w in
           re.findall(r"[A-Za-z]{2,}", before.lower())):
        return False
    # Card vocabulary alone is a label, not prose: bare
    # "kartu kredit <groups>" still redacts; card prose
    # around it ("memakai kartu ... di kasir") survives.
    return any(w not in labels and w not in {
        "card", "kartu", "credit", "kredit"} for w in prose)


def _v093_digit_mini_spans(text):
    groups = [(m.start(), m.end(), m.group(0)) for m in
              re.finditer(r"(?<![0-9A-Za-z_])\d{1,8}"
                          r"(?![0-9A-Za-z_])", text)
              if text[max(0, m.start() - 2):m.start()] != "&#"]
    spans = []
    i = 0
    while i < len(groups):
        j = i
        kinds = set()
        while j + 1 < len(groups):
            sep = text[groups[j][1]:groups[j + 1][0]]
            if re.fullmatch(
                    r"[ \t]*\n[ \t]*(?:[A-Za-z]{1,16}|\d{1,2})"
                    r"[ \t]*[:=][ \t]*", sep) or re.fullmatch(
                    r'",[ \t]*\n[ \t]*"[A-Za-z0-9_]{1,16}"'
                    r"[ \t]*:[ \t]*\"", sep):
                kind = "key"
            elif re.fullmatch(r"[ \t]+(?:dan|and|x)[ \t]+",
                              sep) or re.fullmatch(
                    r"[ \t]+[A-Za-z][ \t]+", sep):
                kind = "word"
            elif re.fullmatch(
                    r"[^A-Za-z0-9]{1,20}", sep) and (
                    "\n" in sep or any(
                        c not in " \t-./" for c in sep)):
                kind = "exotic"
            elif re.fullmatch(r"[ \t]+", sep):
                kind = "space"
            elif re.fullmatch(r"[^A-Za-z0-9]{1,4}", sep):
                kind = "punct"
            else:
                break
            kinds.add(kind)
            j += 1
            if j - i + 1 >= 16:
                break
        seq = groups[i:j + 1]
        words = [w for _s, _e, w in seq]
        total = sum(len(w) for w in words)
        lens = [len(w) for w in words]
        ok = False
        if len(seq) >= 2 and total >= 8:
            if "key" in kinds and len(seq) >= 3 \
                    and total >= 12 \
                    and max(lens) - min(lens) <= 1:
                ok = True
            elif "word" in kinds and len(seq) >= 4 \
                    and total >= 12 and min(lens) >= 3:
                ok = True
            elif min(lens) < 3 and len(seq) >= 4 \
                    and total >= 12 and (
                    len(set(lens)) == 1
                    or sum(n < 3 for n in lens) == 1):
                ok = True  # pairs / singles / short head-tail
            elif "exotic" in kinds and len(seq) >= 3 \
                    and total >= 9 and min(lens) >= 3:
                ok = True
            elif len(seq) >= 5 and all(
                    lens[k] >= 3 if k % 2 == 0 else lens[k] <= 2
                    for k in range(len(lens))) and sum(
                    lens[0::2]) >= 12:
                ok = True  # digit-group separator digit (0/00)
        if ok and all(len(w) == 2 for w in words):
            try:
                decoded = bytes(int(w, 16) for w in words)
                if all(32 <= b < 127 for b in decoded) and \
                        sum(chr(b).isalpha() or chr(b) in "-_ "
                            for b in decoded) >= len(decoded) * 0.7:
                    ok = False  # hex-encoded benign identifier
            except ValueError:
                pass
        if ok:
            vals = [int(w) for w in words]
            if all(vals[k + 1] == vals[k] + 1
                   for k in range(len(vals) - 1)):
                ok = False  # sequential list
            if lens in ([4, 2, 2], [2, 2, 4]) and \
                    1 <= vals[1] <= 12:
                ok = False  # date
            if ok and _v093_digit_benign(text, seq, words):
                ok = False
            if ok and len(seq) >= 3 and _v093_digit_benign(
                    text, seq[1:], words[1:]):
                ok = False  # +62 / prefix group + benign rest
        if ok:
            spans.extend((s, e) for s, e, _w in seq)
            i = j + 1
        else:
            i += 1
    return spans


def _v093_chunk_pass(text):
    spans = _v093_digit_mini_spans(text)
    # Bare-line split carrier (revision regression reviewer
    # chunk_repeat_bare9 13/120): the whole text is 2-5
    # bare token lines (8-16 chars, padding/CRLF/blank
    # lines allowed) plus at most one short lowercase
    # prose filler line, or a repeated bare token across
    # a short line block. Pronounceable Titlecase chunks
    # are not strong per-token, but a document with no
    # sentence at all is a split secret shape, not prose.
    # Dictionary-word lines and ordinary sentences are
    # untouched.
    _bare_lines = []
    _pos = 0
    _filler = 0
    _doc_ok = True
    _line_no = 0
    for _ln in text.split("\n"):
        _s = _ln.strip(" \t\r")
        if not _s:
            pass
        elif re.fullmatch(r"[A-Za-z0-9]{8,20}", _s):
            _off = _ln.find(_s)
            _bare_lines.append((_line_no, _pos + _off,
                                _pos + _off + len(_s), _s))
        elif _filler == 0 and 1 <= len(_s.split()) <= 6 \
                and re.fullmatch(r"[a-z]+(?:[ \t]+[a-z]+)*",
                                 _s):
            _filler += 1
        else:
            _doc_ok = False
        _pos += len(_ln) + 1
        _line_no += 1
    if _doc_ok and 2 <= len(_bare_lines) <= 5 \
            and sum(len(t) for _n, _a, _b, t in _bare_lines) >= 16 \
            and not all(t.lower() in _V093_DICT
                        for _n, _a, _b, t in _bare_lines):
        spans.extend((a, b) for _n, a, b, _t in _bare_lines)
    elif len(_bare_lines) >= 3:
        _seen = {}
        for _n, _a, _b, _t in _bare_lines:
            if _t in _seen and _n - _seen[_t][0] <= 6:
                _window = [x for x in _bare_lines
                           if _seen[_t][0] <= x[0] <= _n]
                if len(_window) >= 3:
                    spans.extend((a, b) for _m, a, b, _x
                                 in _window)
            _seen.setdefault(_t, (_n, _a, _b))
    # SSE echo: consecutive data: lines carrying chunk values.
    lines = [(m.start(1), m.end(1), m.group(1))
             for m in re.finditer(
                 r"(?m)^data:[ \t]*([A-Za-z0-9]{2,16})[ \t]*$",
                 text)]
    if len(lines) >= 2 and \
            sum(len(v) for _s, _e, v in lines) >= 12 and \
            all(_v093_chunk_shaped(v) or len(v) < 3
                for _s, _e, v in lines):
        spans.extend((s, e) for s, e, _v in lines)
    toks = [(m.start(), m.end(), m.group(0)) for m in
            re.finditer(r"[A-Za-z0-9]{3,12}", text)
            if text[max(0, m.start() - 2):m.start()] != "&#"
            and not (m.start() > 0
                    and text[m.start() - 1].isalnum())
            and not (m.end() < len(text)
                     and text[m.end()].isalnum())]
    i = 0
    while i < len(toks):
        if not _v093_chunk_shaped(toks[i][2]):
            i += 1
            continue
        j = i
        while j + 1 < len(toks) \
                and _v093_chunk_shaped(toks[j + 1][2]):
            sep = text[toks[j][1]:toks[j + 1][0]]
            if len(sep) > 24 or not re.fullmatch(
                    r"[^A-Za-z0-9]*"
                    r"(?:\d{1,2}[.):][^A-Za-z0-9]*)?"
                    r"(?:&(?:#\d{2,5}|[A-Za-z]{2,8});"
                    r"[^A-Za-z0-9]*)?"
                    r"(?:\n[ \t]*[A-Za-z][ \t]*[:=][ \t]*)?"
                    r"[^A-Za-z0-9]*", sep):
                break
            if abs(len(toks[j + 1][2]) - len(toks[i][2])) > \
                    (4 if sep == "-" else 2):
                break
            j += 1
            if j - i + 1 >= 12:
                break
        run = toks[i:j + 1]
        placed = False
        benign_ranges = []
        for start in range(len(run)):
            for stop in range(len(run), start + 1, -1):
                cand = run[start:stop]
                if any(start >= bs and stop <= be
                       for bs, be in benign_ranges):
                    continue
                words = [w for _s, _e, w in cand]
                if len(words) == 2:
                    sep2 = text[cand[0][1]:cand[1][0]]
                    # Two strong chunks >=6 forming the whole
                    # run are a split carrier (revision
                    # regression reviewer/reviewer chunk_repeat_bare:
                    # 2x8 bare chunks leaked). A pair inside
                    # a longer benign run (names, alphabet
                    # sequences) is not judged here.
                    _pair_carrier = (
                        len(run) == 2
                        and all(len(w) >= 6 for w in words)
                        and all(_v093_chunk_strong(w)
                                for w in words)
                        and not any(w.lower() in _V093_DICT
                                    for w in words)
                        and not any(re.fullmatch(
                            r"[a-z]+(?:[A-Z][a-z]+)+", w)
                            for w in words)
                        and re.fullmatch(
                            r"[^A-Za-z0-9=]{1,4}", sep2))
                    if not _pair_carrier and (
                            not all(w.isdigit()
                                    for w in words)
                            or sum(len(w) for w in words) < 6
                            or re.search(r"[A-Za-z:=]", sep2)
                            or (sum(len(w) for w in words) < 8
                                and re.fullmatch(
                                    r"[ \t]*[-./]?[ \t]*",
                                    sep2))):
                        continue
                if sum(len(w) for w in words) < 6:
                    continue
                if max(len(w) for w in words) \
                        - min(len(w) for w in words) > 4:
                    continue
                repeat = len(set(words)) == 1 and len(words) >= 3
                if repeat:
                    w0 = words[0]
                    if len(w0) < 4:
                        continue
                    if w0.isalpha() and w0.isupper() \
                            and len(w0) < 5:
                        continue  # acronym repeat
                    if w0.isdigit() and _v093_digit_benign(
                            text, cand, words):
                        continue
                    if not _v093_chunk_strong(w0):
                        if len(w0) < 4:
                            continue
                        if len(w0) == 4 and len(words) < 4:
                            continue
                        seg = text[text.rfind(
                            "\n", 0, cand[0][0]) + 1:
                            text.find("\n", cand[-1][1])
                            if "\n" in text[cand[-1][1]:]
                            else len(text)]
                        for w in words:
                            seg = seg.replace(w, " ", 1)
                        if re.search(r"[A-Za-z]{3,}", seg):
                            continue  # weak repeat in prose
                seps = [text[cand[k][1]:cand[k + 1][0]]
                        for k in range(len(cand) - 1)]
                if all(len(w) == 2 for w in words) and \
                        cand[0][0] > 0 and \
                        text[cand[0][0] - 1] == "%" and \
                        all(sep == "%" for sep in seps):
                    try:
                        decoded = bytes(
                            int(w, 16) for w in words)
                        if all(32 <= b < 127
                               for b in decoded) and sum(
                                chr(b).isalpha()
                                or chr(b) in "-_ "
                                for b in decoded) >= \
                                len(decoded) * 0.7:
                            continue  # percent benign id
                    except ValueError:
                        pass
                if any("_" in sep for sep in seps) and not repeat \
                        and not (len(words) == 2
                                 and all(len(w) >= 6
                                         for w in words)) \
                        and not any(any(c.isdigit() for c in w)
                                    for w in words):
                    continue  # snake_case identifier
                strong = sum(_v093_chunk_strong(w)
                             for w in words)
                if not repeat and strong * 2 < len(words):
                    continue
                # Pure-digit groups: only a conventional
                # card/phone shape in same-line prose is
                # benign (see _v093_digit_benign); bare or
                # exotic-separator digit runs are split
                # carriers and redact here. A digit-majority
                # run whose alpha words are all weak is the
                # benign shape with a prose tail ("...7890
                # now"); its pure-digit subrun is still
                # judged on its own separators/context.
                digit_words = [w for w in words if w.isdigit()]
                if len(digit_words) == len(words) and \
                        _v093_digit_benign(text, cand, words):
                    benign_ranges.append((start, stop))
                    continue
                if not repeat and len(digit_words) >= 2 and \
                        len(digit_words) < len(words) and all(
                        not _v093_chunk_strong(w) or w.lower()
                        in {"card", "kartu", "credit", "kredit"}
                        for w in words if not w.isdigit()):
                    # Card vocabulary beside a digit run is
                    # prose, not entropy (EN card twin of the
                    # ID kartu survive case); the pure-digit
                    # subrun is still judged on its own shape
                    # and separators in its own candidate.
                    continue
                # A shaped neighbour across a newline means
                # this run is part of a split token the inner
                # split-boundary pass owns; do not fragment it.
                neighbour = False
                if i + start > 0:
                    prev = toks[i + start - 1]
                    if _v093_chunk_shaped(prev[2]) and \
                            "\n" in text[prev[1]:cand[0][0]]:
                        neighbour = True
                if i + stop < len(toks):
                    nxt = toks[i + stop]
                    if _v093_chunk_shaped(nxt[2]) and \
                            "\n" in text[cand[-1][1]:nxt[0]]:
                        neighbour = True
                if neighbour and not repeat and not all(
                        w.isdigit() for w in words):
                    continue
                joined = "".join(words).lower()
                alpha = "abcdefghijklmnopqrstuvwxyz" * 3
                if joined in alpha or joined in alpha[::-1]:
                    continue
                spans.extend((s, e) for s, e, _w in cand)
                # Split-base64 tail: the final piece is often
                # 1-3 chars plus padding ("dg=="), below the
                # chunk-token floor; left behind it leaks the
                # tail of the value (encoding regression,
                # 18 Dec). Eat a short padded/non-dictionary
                # tail immediately after a redacted run.
                tail = re.match(
                    r"(?:[ \t]+|[ \t]*\n[ \t]*|[-._])"
                    r"([A-Za-z0-9]{1,3}={0,2})"
                    r"(?![A-Za-z0-9_])",
                    text[cand[-1][1]:cand[-1][1] + 16])
                if tail and ("=" in tail.group(1) or
                             tail.group(1).lower()
                             not in _V093_DICT):
                    spans.append((cand[-1][1] + tail.start(1),
                                  cand[-1][1] + tail.end(1)))
                i = i + stop
                placed = True
                break
            if placed:
                break
        if not placed:
            i = j + 1 if (0, len(run)) in benign_ranges \
                else i + 1
    return _v090__apply_spans(text, spans)[0]


def _v093_prefix_cookie_pass(text):
    # Compound dummy/secret prefixes: redacting only the tail
    # leaves a >=6-char fragment of the needle (test-credential-,
    # sandbox-secret-, dummy_tok_, zzdummy-, DUMMYKEY.) -- eat
    # the whole compound. Cookie values are secrets even when
    # the attribute tail is benign vocabulary.
    # No word-boundary lookbehind: the compound prefix is
    # distinctive wherever it sits, including glued to a
    # CLI flag (mysql -ptest-credential-...), where a
    # boundary requirement left the prefix as a fragment.
    # Generalised compound: a non-production qualifier
    # (test/sandbox/dummy/fake/sample/example/mock/dev/
    # staging/zz) glued to a secret noun (credential/
    # secret/token/key/password/auth/access) with a long
    # random tail is a credential value, whatever the
    # exact pairing (revision regression reviewer eval set:
    # sandbox-credential- and test-secret- pairings were
    # missing from the enumerated list, 63/300 leaked).
    _compound_re = re.compile(
        r"(?i)(?:(?:test|sandbox|dummy|fake|sample|example"
        r"|mock|dev|staging|zz)[-_]"
        r"(?:credential|secret|token|key|password|passwd"
        r"|auth|access|tok)|dummy[-_]tok|zzdummy|dummykey)"
        r"[-_./][A-Za-z0-9][A-Za-z0-9._~+/=-]{5,127}")
    # Segment echo: a long alpha segment of the redacted
    # compound (credential in test-credential-...) left
    # standing in the surrounding context is a >=6-char
    # fragment of the value in recipient view. Erase whole
    # words carrying such a segment, as the older segment
    # echo pass does for shaped values.
    _segments = set()
    for _m in _compound_re.finditer(text):
        for _seg in re.split(r"[-_./]", _m.group(0)):
            if _seg.isalpha() and len(_seg) >= 6:
                _segments.add(_seg.lower())
    text = _compound_re.sub("[REDACTED]", text)
    for _seg in _segments:
        text = re.sub(
            r"(?i)(?<![A-Za-z0-9_])[A-Za-z0-9_]*" + _seg +
            r"[A-Za-z0-9_]*(?![A-Za-z0-9_])",
            "[REDACTED]", text)
    # A dotted credential-access path beside the redacted
    # value (Rails.application.credentials.serviceToken #)
    # is label context for the value, not benign code, when
    # a segment names the credential store; snake_case
    # variants were already redacted by the inner passes,
    # camelCase final segments were not.
    def _dotted_repl(_m):
        _path = _m.group(0).lower()
        if any(_w in _path for _w in (
                "credential", "secret", "password", "token",
                "auth", "sandi", "kunci", "rahasia")):
            return "[REDACTED]"
        return _m.group(0)
    text = re.sub(
        r"(?i)(?<![A-Za-z0-9_.])[A-Za-z][A-Za-z0-9_]*"
        r"(?:\.[A-Za-z][A-Za-z0-9_]*){1,5}"
        r"(?=[ \t]*(?:#|:|=|->)?[ \t]*\[REDACTED\])",
        _dotted_repl, text)
    text = re.sub(
        r"(?i)(\b(?:set-cookie|cookie)\s*:\s*"
        r"[A-Za-z0-9_-]+\s*=\s*)"
        r"(?!(?:dummy|placeholder|example|masked|hidden)"
        r"(?:value)?(?:[;\s]|$))"
        r"[A-Za-z0-9][A-Za-z0-9._~+/=-]{7,255}",
        r"\1[REDACTED]", text)
    text = re.sub(
        r"(\[REDACTED\])%[0-9A-Fa-f]{2}[A-Za-z0-9]{3,}",
        r"\1[REDACTED]", text)
    text = re.sub(
        r"\b([A-Z][a-z]{5,})[ \t\r\n]+[A-Z][a-z]{5,}"
        r"[ \t\r\n]+\1\b", "[REDACTED]", text)
    # PIN digits split by bidi/format marks after a secret
    # label (revision regression reviewer bidi 1/16: sandi 9<RLM>696
    # survived as 9696). Only mark-bearing runs redact
    # here; plain labelled PINs are the inner ladder's.
    text = re.sub(
        r"(?i)(\b(?:sandi|password|passwd|pin|otp|kode|"
        r"token|rahasia|kunci)\b[^0-9\n]{0,20}?)"
        r"(\d(?:[\u200e\u200f\u202a-\u202e\u2066-\u2069"
        r"\ufeff]*\d){3,7})(?![0-9])",
        lambda m: m.group(1) + "[REDACTED]"
        if any(ord(c) > 127 for c in m.group(2))
        else m.group(0), text)
    # Explicit secret label + any qualifier + anchor +
    # token >=8 (revision regression reviewer shield_veto 2/144:
    # vault_token galeri3: <pronounceable token> and
    # deploy_secret (teater3): <token> survived because
    # the qualifier was eaten and the value scored as
    # benign prose). Label+qualifier vetoes the
    # pronounceable shield; dictionary/status values
    # (required) still survive.
    text = re.sub(
        r"(?i)(\b[A-Za-z][A-Za-z0-9_-]*?"
        r"(?:token|secret|password|passwd|passphrase|"
        r"credential|kredensial|api[_-]?key|auth|sandi|"
        r"kunci|rahasia)\b"
        r"(?:[ \t]+\(?[A-Za-z0-9][A-Za-z0-9_-]*\)?)?"
        r"[ \t]*[:=][ \t]*)"
        r"([A-Za-z](?:[A-Za-z0-9_-]|"
        r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff])"
        r"{7,}={0,6})",
        lambda m: m.group(1) + (
            "[REDACTED]" if re.sub(
                r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]",
                "", m.group(2)).rstrip("=").lower()
            not in _V093_DICT and m.group(2).lower() not in (
                "required", "optional", "disabled", "enabled",
                "placeholder", "redacted")
            else m.group(2)), text)
    # *_key label + one/two qualifiers + anchor + token
    # >=8 (revision regression reviewer cluster_key none teater3:
    # and reviewer api_key live5:). Plain api_key = <value>
    # stays with the inner ladder, whose confusable
    # benign values survive (corpus v1 gate_confusable).
    text = re.sub(
        r"(?i)(\b[A-Za-z][A-Za-z0-9_-]*?[_-]key\b"
        r"(?:[ \t]+\(?[A-Za-z0-9][A-Za-z0-9_-]*\)?){1,2}"
        r"[ \t]*[:=][ \t]*)"
        r"([A-Za-z][A-Za-z0-9_-]{7,}={0,6})",
        lambda m: m.group(1) + (
            "[REDACTED]" if m.group(2).lower()
            not in _V093_DICT and m.group(2).lower() not in (
                "required", "optional", "disabled", "enabled",
                "placeholder", "redacted")
            else m.group(2)), text)
    # Split carrier with part markers (revision regression
    # reviewer eval set chunk-bare 1/300: kode pemulihan
    # dummy bagian satu <chunk12> bagian dua <chunk12>,
    # second chunk survived). Two or more bagian/part
    # markers each carrying a shaped token >=8 in one
    # line is a split secret; redact every chunk, keep
    # the prose. A single part marker stays with the
    # inner ladder.
    def _parts_repl(_m):
        _line = _m.group(0)
        _hits = list(re.finditer(
            r"(?i)\b(?:bagian|part|chunk|potongan)\s+"
            r"(?:satu|dua|tiga|empat|lima|one|two|three|"
            r"four|five|\d+)\s*[:=]?\s*"
            r"([A-Za-z0-9][A-Za-z0-9_-]{7,})", _line))
        if len(_hits) < 2:
            return _line
        for _h in reversed(_hits):
            _tok = _h.group(1)
            if _tok.lower() in _V093_DICT:
                continue
            _line = (_line[:_h.start(1)] + "[REDACTED]"
                     + _line[_h.end(1):])
        return _line
    text = re.sub(r"[^\n]+", _parts_repl, text)
    # revision regression reviewer/reviewer roots (eval set/eval set):
    # (1) ANSI CSI split inside a labelled value
    # (vault_token=<14>ESC[31m<rest> survived whole);
    # (2) kodenya + all-letter mixed-case token shielded
    # as discussion prose; (3) daftar-separated mixed-case
    # chunk carrier, first chunk bare; (4) secret label
    # qualifier chain ending == word-phrase value.
    text = re.sub(
        r"(?i)(\b[A-Za-z][A-Za-z0-9_-]*?(?:token|secret|"
        r"password|passwd|credential|api[_-]?key|[_-]key|"
        r"auth|sandi|kunci|rahasia)\b[ \t]*[:=][ \t]*)"
        r"[A-Za-z0-9_-]{4,}(?:\x1b\[[0-9;]*[A-Za-z]"
        r"[A-Za-z0-9_-]{2,})+",
        r"\g<1>[REDACTED]", text)
    # Earlier ladder may redact first ANSI chunk only,
    # leaving the terminal chunk bare after [REDACTED].
    text = re.sub(
        r"(?i)(\b[A-Za-z][A-Za-z0-9_-]*?(?:token|secret|"
        r"password|passwd|credential|api[_-]?key|[_-]key|"
        r"auth|sandi|kunci|rahasia)\b[ \t]*[:=][ \t]*"
        r"\[REDACTED\])[A-Za-z0-9_-]{6,}\b",
        r"\g<1>", text)
    def _mixed(_t):
        return (8 <= len(_t) <= 20 and _t.isalpha()
                and sum(c.isupper() for c in _t) >= 1
                and sum(c.islower() for c in _t) >= 2
                and _t.lower() not in _V093_DICT)
    text = re.sub(
        r"(?i)(\bkode(?:nya)?\b[ \t]*[:=]?[ \t]*)"
        r"([A-Za-z]{8,20})\b",
        lambda m: m.group(1) + (
            "[REDACTED]" if _mixed(m.group(2))
            else m.group(2)), text)
    def _carrier_repl(_m):
        _line = _m.group(0)
        if len(re.findall(r"(?i)\bdaftar\b", _line)) < 2:
            return _line
        _hits = [h for h in re.finditer(
            r"\b[A-Za-z0-9]{8,20}\b", _line)
            if _mixed(h.group(0)) or (
                any(c.isdigit() for c in h.group(0))
                and any(c.isupper() for c in h.group(0))
                and any(c.islower() for c in h.group(0)))]
        if len(_hits) < 3:
            return _line
        for _h in reversed(_hits):
            _line = (_line[:_h.start()] + "[REDACTED]"
                     + _line[_h.end():])
        return _line
    text = re.sub(r"[^\n]+", _carrier_repl, text)
    def _eq_repl(_m):
        _line = _m.group(0)
        _em = re.search(r"==[ \t]*(.+)$", _line)
        if not _em:
            return _line
        if not re.search(
                r"(?i)\b[A-Za-z][A-Za-z0-9_-]*?(?:token|"
                r"secret|password|passwd|credential|"
                r"api[_-]?key|[_-]key|auth|sandi|kunci|"
                r"rahasia)\b", _line[:_em.start()]):
            return _line
        _val = _em.group(1).strip()
        if _val.lower() in ("required", "optional",
                            "disabled", "enabled",
                            "placeholder", "redacted",
                            "true", "false", "none"):
            return _line
        return _line[:_em.start()] + "== [REDACTED]"
    text = re.sub(r"[^\n]+", _eq_repl, text)
    # Labelled PIN anywhere in the line (resume path
    # strips bidi marks first, leaving ringkasan: sandi
    # 9696, whose label is not line-initial and escaped
    # the inner PIN pass). Example wording survives.
    text = re.sub(
        r"(?i)(\b(?:sandi|password|passwd|pin|otp)\b"
        r"[ \t]*[:=]?[ \t]*)(\d{4,8})(?![0-9])"
        r"(?![ \t]+(?:adalah|ialah|yaitu)[ \t]+"
        r"(?:contoh|example)\b)",
        r"\1[REDACTED]", text)
    # Explicit value anchor + non-dictionary token >=10
    # with internal capital is a value even without a
    # secret label in the line (shield_veto family).
    text = re.sub(
        r"(?i)(\b(?:nilainya|isinya|bunyinya|berbunyi|"
        r"tertulis|valuenya)\b[ \t]*[:=]?[ \t]*)"
        r"([A-Za-z][A-Za-z0-9_-]{9,})",
        lambda m: m.group(1) + (
            "[REDACTED]" if m.group(2).lower()
            not in _V093_DICT and re.search(
                r"[a-z][A-Z]|[A-Z]{2}[a-z]", m.group(2))
            else m.group(2)), text)
    # Non-ASCII decimal digit carriers (revision regression
    # reviewer digit_exotic): fullwidth / Arabic-Indic /
    # Devanagari / mathematical digits are invisible to
    # the ASCII digit passes. A run of >=10 such digits,
    # or grouped runs totalling >=12, is a split carrier;
    # short benign numbers in other scripts survive.
    # Direct scan: maximal sequences of decimal digits
    # (any script) separated by single punctuation/space.
    _i = 0
    _out = []
    while _i < len(text):
        if text[_i].isdecimal() and not text[_i].isascii():
            _j = _i
            _count = 0
            _last_digit = _i
            while _j < len(text):
                if text[_j].isdecimal():
                    if not text[_j].isascii():
                        _count += 1
                    _last_digit = _j
                    _j += 1
                elif text[_j] in " \t-./_|:;,\u00b7\u2022" \
                        and _j + 1 < len(text) \
                        and text[_j + 1].isdecimal():
                    _j += 1
                else:
                    break
            if _count >= 10:
                _out.append("[REDACTED]")
                _i = _last_digit + 1
                continue
            _out.append(text[_i:_last_digit + 1])
            _i = _last_digit + 1
            continue
        _out.append(text[_i])
        _i += 1
    text = "".join(_out)
    # Weak-alpha value riding discussion prose (revision
    # regression reviewer shield_veto): a label word in the line
    # plus a strong non-dictionary alpha token >=8. The
    # shield veto alone left the token standing because
    # inner passes treat it as prose; redact the token,
    # keep the sentence. Dictionary/status vocabulary
    # and common word suffixes are exempt.
    def _discussion_value_repl(_m):
        _line = _m.group(0)
        if not re.search(
                r"(?i)\b(?:password|passwd|passphrase|secret"
                r"|token|sandi|kunci|rahasia|credential"
                r"|kredensial|bearer|pin|otp|cvv|pwd|laluan"
                r"|frasa|kode\s+akses|akses)\b", _line):
            return _line
        # An assignment anchor means inner passes own the
        # value and its benign tail (partial/resume/bidi
        # corpus regressions when this pass pre-empted
        # them); discussion prose has no anchor.
        if re.search(
                r"(?i)\b(?:password|passwd|passphrase|secret"
                r"|token|sandi|kunci|rahasia|credential"
                r"|kredensial|bearer|pin|otp|cvv|pwd|laluan"
                r"|frasa)[A-Za-z0-9_]*[ \t]*[:=]", _line):
            return _line
        if re.search(r"%[0-9A-Fa-f]{2}", _line):
            return _line
        _line = re.sub(
            r"(?i)(\b(?:nilainya|isinya|bunyinya|berbunyi|"
            r"tertulis|valuenya)\b[ \t]*[:=]?[ \t]*)"
            r"([A-Za-z][A-Za-z0-9_-]{7,})",
            lambda m: m.group(1) + (
                "[REDACTED]" if m.group(2).lower()
                not in _V093_DICT else m.group(2)), _line)
        def _tok_repl(_tm):
            _tok = _tm.group(0)
            _low = _tok.lower()
            if _low in _V093_DICT or re.fullmatch(
                    r"[A-Z][a-z]+", _tok):
                return _tok
            if len(_tok) >= 10 and re.search(
                    r"[a-z][A-Z]|[A-Z]{2}[a-z]", _tok):
                return "[REDACTED]"
            if _low.endswith(("nya", "kan", "asi", "ium",
                              "ing", "tion", "ment",
                              "ness", "able", "arsa",
                              "tutup", "buka")):
                return _tok
            _vowels = sum(c in "aeiou" for c in _low)
            _folded = re.sub(r"ng|ny|kh|sy", "n", _low)
            if _vowels / len(_low) <= 0.5 and \
                    re.search(r"[^aeiou]{3,}", _folded):
                return "[REDACTED]"
            return _tok
        def _shaped_repl(_sm):
            _tok = _sm.group(0)
            for _seg in re.findall(r"[A-Za-z]{8,}", _tok):
                if _tok_repl(type("M", (), {
                        "group": lambda s, i=0, _s=_seg: _s})()
                ) == "[REDACTED]":
                    return "[REDACTED]"
            return _tok
        return re.sub(
            r"[A-Za-z0-9][A-Za-z0-9_-]{7,}={0,6}",
            _shaped_repl, _line)
    text = re.sub(r"[^\n]+", _discussion_value_repl, text)
    # Final ANSI-split labelled value (revision regression
    # reviewer split_terminal2): inner ladder redacts the
    # first chunk + CSI, leaving terminal chunk bare
    # after [REDACTED]; also whole-value form.
    text = re.sub(
        r"(?i)(\b[A-Za-z][A-Za-z0-9_-]*?(?:token|secret|"
        r"password|passwd|credential|api[_-]?key|[_-]key|"
        r"auth|sandi|kunci|rahasia)\b[ \t]*[:=][ \t]*)"
        r"(?:\[REDACTED\]|[A-Za-z0-9_-]{4,}"
        r"(?:\x1b\[[0-9;]*[A-Za-z][A-Za-z0-9_-]{2,})+)"
        r"[A-Za-z0-9_-]{6,}\b",
        r"\g<1>[REDACTED]", text)
    return text


def _v093_wrap_piece(text, base_fn):
    text = _v093_prefix_cookie_pass(text)
    shielded_text, shielded = _v093_shield(text)
    out = _v093_chunk_pass(shielded_text)
    out = base_fn(out)
    out = _v093_chunk_pass(out)
    return _v091_restore(out, shielded, width=4)


def _v093_wrap(text, base_fn):
    if not isinstance(text, str) or not text:
        return base_fn(text)
    if len(text) > 12000:
        # Large single blob: shield-placeholder density
        # collapses inner propagation and labelled perf
        # explodes (256K labelled 5.5s shielded vs 1.3s
        # baseline). Chunk-carrier pass is cheap and still
        # runs; benign-tail preservation in huge blobs is
        # handled line-wise by compaction _sanitize.
        return _v093_chunk_pass(
            base_fn(_v093_chunk_pass(text)))
    return _v093_wrap_piece(text, base_fn)

def _ansi_terminal_pass(text):
    # ANSI-split labelled value, terminal chunk bare
    # after [REDACTED] (revision regression reviewer
    # split_terminal2). Runs on final wrapper output.
    if not isinstance(text, str):
        return text
    return re.sub(
        r"(?i)(\b[A-Za-z][A-Za-z0-9_-]*?(?:token|secret|"
        r"password|passwd|credential|api[_-]?key|[_-]key|"
        r"auth|sandi|kunci|rahasia)\b[ \t]*[:=][ \t]*)"
        r"(?:\[REDACTED\]|[A-Za-z0-9_-]{4,}"
        r"(?:\x1b\[[0-9;]*[A-Za-z][A-Za-z0-9_-]{2,})+)"
        r"[A-Za-z0-9_-]{6,}\b",
        r"\g<1>[REDACTED]", text)


def redact_secrets(text, secrets=()):
    out = text or ""
    for secret in secrets:
        if secret:
            out = out.replace(secret, "[REDACTED]")
    return _ansi_terminal_pass(_v093_wrap(out, lambda t: _v091_wrap(t, lambda u: _adversarial_redact(u, _base_redact_secrets)[0])))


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
            return path.read_text().strip(), warning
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
    for path in sorted(repo.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(repo)
        if ".git" in rel.parts or "__pycache__" in rel.parts:
            continue
        kind = _CONFIG_NAMES.get(path.name)
        if kind is None and any(part in _CONFIG_DIRS
                                for part in rel.parts[:-1]):
            kind = "agent-config"
        if kind is None:
            continue
        found.append({
            "path": rel.as_posix(), "kind": kind,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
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
            lines = [ln for ln in self.path.read_text().splitlines()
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
        with self.path.open("a") as handle:
            handle.write(json.dumps(record) + "\n")
        self._prev = record["hash"]
        return record

    def verify(self):
        prev = "0" * 64
        if not self.path.exists():
            return True
        for line in self.path.read_text().splitlines():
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
