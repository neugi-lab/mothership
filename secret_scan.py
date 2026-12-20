#!/usr/bin/env python3
"""Deterministic secret/home-path scan for the public repo tree.

Scans text files outside generated corpora and result raw responses.
Reports pattern names and file paths only; matched secret text is never
printed. Exit 1 on any hit, exit 2 when the root does not exist (a
missing tree is not a clean tree).

Format coverage (v0.5.3 lane C): cloud/provider keys (AWS, GCP,
GitHub, GitLab, OpenAI/Anthropic/OpenRouter/Groq/xAI style, Stripe,
Slack, Telegram bot, HuggingFace, npm, PyPI, SendGrid, Shopify,
Linear, Notion, Supabase, age, Vault), JWTs, private-key blocks,
bearer tokens, quoted and unquoted secret assignments, credentials
embedded in URLs/connection strings, and home paths (POSIX + Windows).
Shell/JS/HTML/config/env files are scanned, not only Python/Markdown.

Fail-closed (v0.6.3 lane C): a file the scan cannot actually read
is a hit, not a clean skip -- oversize text, a broken symlink, a
symlink into a skipped corpus/results dir, and text hiding behind
a binary suffix are all reported. Only the root secret_scan.py
(pattern definitions) is exempt; a same-named file deeper in the
tree is scanned like any other.

Evasion closure (v0.6.4 lane C): JSON-quoted keys and secret-
bearing names with suffixes (aws_secret_access_key), unquoted
YAML values, Basic-auth headers, hyphen/dot home usernames, a
secret in the filename, a secret appended to a real binary
(polyglot -- binary files are scanned, not skipped), NUL-prefix
and UTF-16/32 text without BOM, FIFOs/devices in the tree, an
oversize binary with an appended secret (chunk-scanned), and
credentials in .git/config are all reported.

Evasion closure (v0.6.7 lane C): secrets in URL query params
(?api_key=...), auth headers beyond Bearer/Basic, provider
formats the list missed (DigitalOcean, Discord, Azure
connection strings, Twilio, Square, Alibaba, Tencent),
base64/hex encodings of known key prefixes, quoted passphrases
with spaces, short mixed-case assigned secrets, and a Windows
home path with no trailing slash are all reported. Split-
variable concatenation (a="sk-"; key=a+b) and whole-secret
base64 with no known prefix remain out of reach of a pattern
scan and are labelled residual, not claimed covered.

Shipped-tree coverage (v0.6.8 lane C): results/ and every
workspace corpus ship in the full package, so they are scanned
with the full pattern set instead of skipped -- "hits=0" now
covers the shipped tree. The only grandfathered exceptions
are named planted-fixture/log artifacts whose synthetic
password, credential URL, or log home path is the fixture
itself (GRANDFATHERED below; every other pattern still scans
those files). __pycache__ non-bytecode files and .git/objects get a
filename + printable-strings pass over high-confidence
formats (packfiles carry home paths and pattern literals by
construction); .pyc bytecode, excluded from the package, is
filename-only with the skip labelled; .git logs/config/
hooks scan full. The root
secret_scan.py exemption is narrowed to its PATTERNS and
PREFILTERS literals; the rest of the file scans like any
other. Pattern additions: generic key names, dotted/colon/
tilde quoted values, plain passphrases, shorter symbol and
lower+digit passwords, env-default fallbacks, chr-join/bytes
list decoding, percent/HTML-entity decoding, query/fragment
key/auth/signature params, Authorization: ApiKey, six more
provider formats, uppercase/offset encodings, and +/@/tilde
home paths. A literal prefilter per pattern keeps the wider
scan fast: a pattern runs only when one of its literal
substrings is present.

Gate closure (v0.6.9 lane C): typed/bytes/walrus/arrow
assignments, access/encryption/auth/ssh/gpg key and
passphrase/seed-phrase names, XML secret elements,
password-only connection URLs, semicolon query secrets,
auth cookies, UNC home paths, hex/octal/fromCharCode
constructions, and encoded runs after arbitrary
padding are reported. Zip/tar/gzip/bzip2/xz members scan
recursively within explicit bounds (corrupt, encrypted,
unsafe, or oversize members fail closed), unreadable
directories are hits, and a provider-format key hidden in
the root scanner's own pattern tables still flags.
"""
import argparse
import base64
import binascii
import gzip
import html
import io
import os
import pathlib
import quopri
import re
import sys
import tarfile
import unicodedata
import urllib.parse
import zipfile

PATTERNS = {
    "aws-access-key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "github-token": r"(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{30,}",
    "gitlab-token": r"glpat-[A-Za-z0-9_\-]{20,}",
    "openai-style-key": r"sk-(?:ant-|or-|proj-)?[A-Za-z0-9_\-]{32,}",
    "groq-key": r"gsk_[A-Za-z0-9]{32,}",
    "xai-key": r"xai-[A-Za-z0-9]{32,}",
    "huggingface-token": r"hf_[A-Za-z0-9]{30,}",
    "stripe-key": r"[sr]k_(?:live|test)_[A-Za-z0-9]{16,}",
    "sendgrid-key": r"SG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}",
    "shopify-token": r"shpat_[A-Fa-f0-9]{32}",
    "linear-key": r"lin_api_[A-Za-z0-9]{32,}",
    "notion-token": r"(?:secret_|ntn_)[A-Za-z0-9]{32,}",
    "supabase-key": r"sbp_[A-Fa-f0-9]{32,}",
    "npm-token": r"npm_[A-Za-z0-9]{32,}",
    "pypi-token": r"pypi-[A-Za-z0-9_\-]{32,}",
    "age-secret-key": r"AGE-SECRET-KEY-1[A-Z0-9]{40,}",
    "vault-token": r"hvs\.[A-Za-z0-9_\-]{20,}",
    "telegram-bot-token": r"\b\d{8,10}:[A-Za-z0-9_\-]{35}\b",
    "jwt": r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\."
           r"[A-Za-z0-9_\-]{8,}",
    "private-key":
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----",
    "bearer-token": r"(?i)bearer[:\s]+[A-Za-z0-9_\-.]{24,}",
    # Name may carry prefixes/suffixes and JSON quotes around the
    # key ("api_key": "...", aws_secret_access_key = "..."); the
    # secret word itself must be a delimited component, so
    # secretary_name does not flag.
    "assigned-secret":
        r"(?i)['\"]?(?:[A-Za-z0-9]+[_-]){0,3}"
        r"(?:api[_-]?key|secret|token|password|passwd|auth|credential|credentials|"
        r"private[_-]?key)(?:[_-](?!(?:env|name|file|path|hint|label|header|field|endpoint|url|uri|issuer)(?![A-Za-z0-9]))[A-Za-z0-9]+){0,3}['\"]?"
        r"\s*(?::\s*[A-Za-z][A-Za-z0-9_.\[\], ]{0,40})?"
        r"\s*(?::=|=>|[:=])\s*(?:\(\s*)?"
        r"(?:(?:#[^\n]*|//[^\n]*)\s*)?"
        r"[bBrRfF]{0,2}['\"`](?!https?://)"
        r"[A-Za-z0-9_\-+/=.:~]{24,}['\"`]",
    # Quoted secret with symbols (P@ssw0rd! style): shorter than
    # the plain pattern, but must mix letters and digits so a
    # placeholder phrase alone does not flag.
    "assigned-secret-symbols":
        r"(?i)['\"]?(?:[A-Za-z0-9]+[_-]){0,3}"
        r"(?:api[_-]?key|secret|token|password|passwd|auth|credential|credentials|"
        r"private[_-]?key)(?:[_-](?!(?:env|name|file|path|hint|label|header|field|endpoint|url|uri|issuer)(?![A-Za-z0-9]))[A-Za-z0-9]+){0,3}['\"]?"
        r"\s*(?::\s*[A-Za-z][A-Za-z0-9_.\[\], ]{0,40})?"
        r"\s*(?::=|=>|[:=])\s*[bBrRfF]{0,2}['\"]"
        r"(?=[^'\"]*\d)(?=[^'\"]*[A-Za-z])"
        r"(?=[^'\"]*[!@#$%^&*])"
        r"[A-Za-z0-9_\-+/=!@#$%^&*.]{12,}['\"]",
    # Connection-string password (Server=..;Password=..;) and
    # x-api-key headers: no quotes, value must mix letters/digits.
    "connection-string-password":
        r"(?i)\b(?:password|pwd)\s*=\s*"
        r"(?=[^;\s]*\d)(?=[^;\s]*[A-Za-z])[^;\s'\"]{10,}",
    "x-api-key-header":
        r"(?i)x-api-key\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{24,}",
    # Unquoted assignment (.env style): value must mix letters and
    # digits so a long variable name alone does not flag.
    # .env style and YAML style (api_key: value), any case.
    "assigned-secret-unquoted":
        r"(?im)^\s*(?:-\s+)?(?:export\s+)?['\"]?"
        r"(?:[A-Za-z0-9]+[_-]){0,3}"
        r"(?:signing[_-]?key|master[_-]?key|session[_-]?key|pwd|"
        r"api[_-]?key|secret|token|password|passwd|auth|credential|credentials|"
        r"private[_-]?key)(?:[_-](?!(?:env|name|file|path|hint|label|header|field|endpoint|url|uri|issuer)(?![A-Za-z0-9]))[A-Za-z0-9]+){0,3}['\"]?"
        r"\s*[:=]\s*"
        r"(?=[A-Za-z0-9_\-./+]*\d)(?=[A-Za-z0-9_\-./+]*[A-Za-z])"
        r"[A-Za-z0-9_\-./+]{20,}(?:\s*(?:#|//).*)?$",
    "cookie-session":
        r"(?i)\b(?:set-)?cookie\s*:\s*[^\n]*"
        r"\b(?:session[_-]?id|sessionid|session|phpsessid|"
        r"jsessionid|connect\.sid|auth[_-]?token|"
        r"access[_-]?token|token|sid|remember|jwt)\s*="
        r"(?=[^;\s]*\d)(?=[^;\s]*[A-Za-z])[^;\s]{16,}",
    "authorization-token":
        r"(?i)authorization\s*:\s*token\s+"
        r"(?=[A-Za-z0-9_\-.]*\d)[A-Za-z0-9_\-.]{20,}",
    "basic-auth":
        r"(?i)authorization\s*:\s*basic\s+"
        r"(?=[A-Za-z0-9+/=]*\d)[A-Za-z0-9+/]{16,}={0,2}",
    "url-credential":
        r"[a-z][a-z0-9+.\-]*://[^/\s:@'\"]*:[^/\s:@'\"]{4,}@",
    # Terminator is a negative lookahead, not a whitelist
    # (v0.7.0 lane C): a backtick or #fragment after the
    # username used to slip the whitelist.
    "home-path":
        r"/(?:home|Users)/[A-Za-z0-9_.][A-Za-z0-9_.+\-@]*"
        r"(?![A-Za-z0-9_.\-])",
    "home-path-windows":
        r"[A-Za-z]:\\Users\\[A-Za-z0-9_][A-Za-z0-9_.+\-@]*"
        r"(?![A-Za-z0-9_.\-])",
    "root-path": r"(?<![A-Za-z0-9_])/root/[A-Za-z0-9_]",
    "slack-token": r"xox[baprs]-[A-Za-z0-9-]{20,}",
    "google-api-key": r"AIza[0-9A-Za-z_\-]{30,}",
    "google-oauth": r"ya29\.[A-Za-z0-9_\-]{20,}",
    "digitalocean-token": r"dop_v1_[a-f0-9]{64}",
    "discord-token":
        r"[A-Za-z0-9_\-]{24}\.[A-Za-z0-9_\-]{6}\."
        r"[A-Za-z0-9_\-]{27,}",
    "azure-account-key":
        r"(?i)AccountKey=[A-Za-z0-9+/]{40,}={0,2}",
    "twilio-key": r"\bSK[0-9a-f]{32}\b",
    "square-token": r"sq0(?:atp|csp)-[A-Za-z0-9_\-]{20,}",
    "alibaba-key": r"\bLTAI[A-Za-z0-9]{12,}\b",
    "tencent-key": r"\bAKID[A-Za-z0-9]{13,}\b",
    # Base64/hex of a known prefix: c2st=sk-, QUtJQ=AKIA,
    # Z2hwXw=ghp_, Z2l0aHViX3BhdF8=github_pat_, eG9i=xoxb;
    # 736b2d=sk-, 414b4941=AKIA, 6768705f=ghp_.
    "encoded-key-prefix":
        r"(?:c2st|QUtJQ|Z2hwXw|Z2l0aHViX3BhdF8|eG9i|eHNr|eHhza)"
        r"[A-Za-z0-9+/=_\-]{20,}",
    "hex-key-prefix":
        r"(?:736[bB]2[dD]|414[bB]4941|6768705[fF])[0-9a-fA-F]{32,}",
    # Secret in a URL query string (?api_key=...): value must
    # mix letters and digits so ?token=example stays clean.
    "url-query-secret":
        r"(?i)[?&#;](?:api[_-]?key|access[_-]?token|auth[_-]?token|"
        r"refresh[_-]?token|id[_-]?token|client[_-]?secret|"
        r"token|secret|password|key|auth|code|session|sid|"
        r"assertion|otp|signature|sig)="
        r"(?=[A-Za-z0-9_\-.%]*\d)(?=[A-Za-z0-9_\-.%]*[A-Za-z])"
        r"[A-Za-z0-9_\-.%]{16,}",
    "auth-header-token":
        r"(?i)(?:x-auth-token|api-key|auth-token|x-api-token)"
        r"\s*[:=]\s*['\"]?"
        r"(?=[A-Za-z0-9_\-.]*\d)(?=[A-Za-z0-9_\-.]*[A-Za-z])"
        r"[A-Za-z0-9_\-.]{20,}",
    # Quoted passphrase with spaces: 3+ words, digit + symbol.
    "assigned-passphrase":
        r"(?i)['\"]?(?:api[_-]?key|secret|token|password|"
        r"passwd|credential|pass[_-]?phrase|seed[_-]?phrase|"
        r"mnemonic)['\"]?\s*(?::=|=>|[:=])\s*['\"]"
        r"(?=[^'\"]*\d)(?=[^'\"]*[!@#$%^&*])"
        r"[A-Za-z0-9]+(?: [A-Za-z0-9!@#$%^&*.]+){2,}['\"]",
    # Short assigned secret (12-23 chars): must mix upper,
    # lower and digit, and not read as a placeholder.
    "assigned-secret-short":
        r"(?i)['\"]?(?:[A-Za-z0-9]+[_-]){0,3}"
        r"(?:api[_-]?key|secret|token|password|passwd|auth|"
        r"credential)(?:[_-][A-Za-z0-9]+){0,3}['\"]?"
        r"\s*[:=]\s*['\"]"
        r"(?!(?:example|test|fake|dummy|sample|placeholder|"
        r"changeme|redacted|your[_-]))"
        r"(?=[A-Za-z0-9]*(?-i:[a-z]))"
        r"(?=[A-Za-z0-9]*(?-i:[A-Z]))"
        r"(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{12,23}['\"]",
    # Generic key names (v0.6.8): signing/master/session key
    # and pwd are secret-bearing names; a bare quoted "key"
    # only flags a long mixed-case value, so UI/data keys
    # naming fields stay clean.
    "assigned-generic-key":
        r"(?i)['\"]?(?:(?:access|encryption|auth|ssh|gpg|"
        r"signing|master|session)[_-]?key|pwd)"
        r"['\"]?\s*(?::\s*[A-Za-z][A-Za-z0-9_.\[\], ]{0,40})?"
        r"\s*(?::=|=>|[:=])\s*[bBrRfF]{0,2}['\"]"
        r"(?=[A-Za-z0-9_\-.]*\d)(?=[A-Za-z0-9_\-.]*[A-Za-z])"
        r"[A-Za-z0-9_\-.]{16,}['\"]",
    "assigned-bare-key":
        r"(?:['\"]key['\"]|\bkey)\s*(?::=|=>|[:=])"
        r"\s*[bBrRfF]{0,2}['\"]"
        r"(?=[A-Za-z0-9]*[a-z])(?=[A-Za-z0-9]*[A-Z])"
        r"(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{24,}['\"]",
    # Plain passphrase (v0.6.8): 4+ words under a password
    # name needs no digit/symbol; password_hint stays clean
    # because the name must end at the assignment.
    "assigned-passphrase-plain":
        r"(?i)['\"]?(?:password|passwd|pass[_-]?phrase|"
        r"seed[_-]?phrase|mnemonic)['\"]?"
        r"\s*(?::=|=>|[:=])\s*"
        r"['\"][A-Za-z]{3,}(?: [A-Za-z]{3,}){3,}['\"]",
    # Lower+digit password (v0.6.8): 16-23 chars with a
    # non-hex letter, so hex ids/hashes stay clean.
    "assigned-secret-lowerdigit":
        r"(?i)['\"]?(?:password|passwd|api[_-]?key|secret)"
        r"['\"]?\s*[:=]\s*['\"]"
        r"(?=[a-z0-9]*[g-z])(?=[a-z0-9]*\d)"
        r"[a-z0-9]{16,23}['\"]",
    # Env lookup with a real default fallback (v0.6.8).
    "env-default-secret":
        r"(?i)(?:getenv|environ\.get)"
        r"\(\s*['\"][^'\"]*(?:key|secret|token|password)"
        r"[^'\"]*['\"]\s*,\s*['\"]"
        r"(?=[A-Za-z0-9_\-.]*\d)(?=[A-Za-z0-9_\-.]*[A-Za-z])"
        r"[A-Za-z0-9_\-.]{16,}['\"]",
    "authorization-apikey":
        r"(?i)authorization\s*:\s*(?:apikey|api-key)\s+"
        r"(?=[A-Za-z0-9_\-.]*\d)[A-Za-z0-9_\-.]{20,}",
    "home-path-tilde":
        r"(?<![A-Za-z0-9_~])~[a-z][a-z0-9_\-]{2,}/",
    "replicate-token": r"\br8_[A-Za-z0-9]{32,}",
    "databricks-token": r"\bdapi[0-9a-f]{32}\b",
    "grafana-token":
        r"\bglsa_[A-Za-z0-9]{32,}(?:_[A-Za-z0-9]{8})?",
    "docker-token": r"\bdckr_pat_[A-Za-z0-9_\-]{20,}",
    "postman-token": r"\bPMAK-[0-9a-fA-F]{20,}",
    "fireworks-key":
        r"\bfw_(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])"
        r"[A-Za-z0-9]{32,}",
    # XML secret element (v0.6.9): <apiKey>value</apiKey> and
    # friends; value must mix letters and digits.
    "xml-secret-element":
        r"(?i)<(?:api[_-]?key|access[_-]?key|secret|token|"
        r"password|passwd|pass[_-]?phrase|credential)>"
        r"(?=[^<\s]*\d)(?=[^<\s]*[A-Za-z])[^<\s]{16,}"
        r"</(?:api[_-]?key|access[_-]?key|secret|token|"
        r"password|passwd|pass[_-]?phrase|credential)>",
    # UNC home path (v0.6.9): \\server\users\name\...
    "home-path-unc":
        r"\\\\[^\\\s'\"]+\\(?:users|home)\\"
        r"[A-Za-z0-9_][A-Za-z0-9_.+\-@]*(?![A-Za-z0-9_.\-])",
    # v0.7.0 lane C: credential formats the list missed.
    "authorization-digest":
        r"(?i)authorization\s*:\s*digest\b[^\n]*"
        r"\bresponse\s*=\s*\"?[0-9a-f]{16,}",
    "slack-webhook":
        r"hooks\.slack\.com/services/T[A-Za-z0-9]{6,}/"
        r"B[A-Za-z0-9]{6,}/[A-Za-z0-9_\-]{16,}",
    "discord-webhook":
        r"discord(?:app)?\.com/api/webhooks/\d{10,}/"
        r"[A-Za-z0-9_\-]{20,}",
    "putty-private-key": r"PuTTY-User-Key-File-\d+\s*:",
    # Nested generic value under a secret-bearing parent:
    # {"credentials": {"value": "..."}} -- the child name
    # alone is not secret-bearing, the parent context is.
    "nested-credential-value":
        r"(?i)['\"](?:credentials?|secret|auth|token|"
        r"password)['\"]\s*:\s*"
        r"\{[\s\S]{0,600}?"
        r"['\"](?:value|key|data|secret|token)['\"]\s*:\s*"
        r"['\"](?=[A-Za-z0-9_\-.]*\d)"
        r"(?=[A-Za-z0-9_\-.]*[A-Za-z])"
        r"[A-Za-z0-9_\-.]{16,}['\"]",
    "nested-credential-yaml":
        r"(?im)^[ \t]*(?:credentials?|secret|auth|token|"
        r"password)[ \t]*:[ \t]*\n"
        r"(?:[ \t]+[^\n]*\n){0,32}?"
        r"[ \t]+(?:value|key|data)[ \t]*:[ \t]*['\"]?"
        r"(?=[A-Za-z0-9_\-.]*\d)(?=[A-Za-z0-9_\-.]*[A-Za-z])"
        r"[A-Za-z0-9_\-.]{16,}",
    # v0.7.1 lane C (P1-3/P1-4): assignment/session/query
    # shapes and bare provider formats the list missed.
    "assigned-secret-subscript":
        r"(?i)\[\s*['\"][^'\"]*"
        r"(?:api[_-]?key|secret|token|password|passwd|auth|"
        r"credential)[^'\"]*['\"]\s*\]\s*[:=]\s*"
        r"['\"](?=[A-Za-z0-9_\-.]*\d)"
        r"(?=[A-Za-z0-9_\-.]*[A-Za-z])"
        r"[A-Za-z0-9_\-.]{16,}['\"]",
    "bare-session":
        r"(?i)\b(?:session[_-]?id|sessionid|connect\.sid|"
        r"phpsessid|jsessionid|sid)\s*=\s*['\"]?"
        r"(?=[A-Za-z0-9_\-.]*\d)"
        r"(?=[A-Za-z0-9_\-.]*[A-Za-z])"
        r"[A-Za-z0-9_\-.]{16,}",
    "authorization-negotiate":
        r"(?i)authorization\s*:\s*negotiate\s+"
        r"(?=[A-Za-z0-9+/=_\-]*\d)"
        r"[A-Za-z0-9+/=_\-]{20,}",
    "oauth-signature":
        r"(?i)\boauth_signature\s*=\s*['\"]?"
        r"(?=[A-Za-z0-9_\-.%]*\d)"
        r"(?=[A-Za-z0-9_\-.%]*[A-Za-z])"
        r"[A-Za-z0-9_\-.%]{16,}",
    "url-userinfo-token":
        r"[a-z][a-z0-9+.\-]*://"
        r"(?=[A-Za-z0-9_.\-]*\d)"
        r"(?=[A-Za-z0-9_.\-]*[A-Za-z])"
        r"[A-Za-z0-9_.\-]{24,}@",
    "perplexity-key": r"\bpplx-[A-Za-z0-9]{32,}",
    "tavily-key": r"\btvly-[A-Za-z0-9_\-]{24,}",
    "pinecone-key": r"\bpcsk_[A-Za-z0-9_\-]{24,}",
    "langsmith-key": r"\blsv2_(?:pt|sk)_[A-Za-z0-9_\-]{24,}",
    "jina-key": r"\bjina_[A-Za-z0-9_\-]{24,}",
    "voyage-key":
        r"\bpa-(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])"
        r"[A-Za-z0-9]{32,}",
    "modal-token":
        r"\ba[ks]-(?=[A-Za-z0-9]*\d)"
        r"(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{32,}",
}
# Literal prefilter (v0.6.8): a pattern runs only when one of
# its substrings (lowercase) appears in the text. Every
# pattern above has a literal anchor; the assigned-secret
# family anchors on its secret-bearing names. This is what
# makes scanning the shipped corpora affordable.
_SECRET_WORDS = ("api_key", "apikey", "api-key", "secret",
                 "token", "password", "passwd", "auth",
                 "credential", "private_key", "privatekey",
                 "private-key")
PREFILTERS = {
    "aws-access-key": ("AKIA", "ASIA"),
    "github-token": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_",
                     "github_pat"),
    "gitlab-token": ("glpat-",),
    "openai-style-key": ("sk-",),
    "groq-key": ("gsk_",),
    "xai-key": ("xai-",),
    "huggingface-token": ("hf_",),
    "stripe-key": ("k_live_", "k_test_"),
    "sendgrid-key": ("SG.",),
    "shopify-token": ("shpat_",),
    "linear-key": ("lin_api_",),
    "notion-token": ("secret_", "ntn_"),
    "supabase-key": ("sbp_",),
    "npm-token": ("npm_",),
    "pypi-token": ("pypi-",),
    "age-secret-key": ("AGE-SECRET-KEY",),
    "vault-token": ("hvs.",),
    "telegram-bot-token": (":",),
    "jwt": ("eyj",),
    "private-key": ("private key",),
    "bearer-token": ("bearer",),
    "assigned-secret": _SECRET_WORDS,
    "assigned-secret-symbols": _SECRET_WORDS,
    "connection-string-password": ("password", "pwd"),
    "x-api-key-header": ("x-api-key",),
    "assigned-secret-unquoted": _SECRET_WORDS + (
        "signing", "master", "session", "pwd"),
    "cookie-session": ("cookie",),
    "authorization-token": ("authorization",),
    "basic-auth": ("basic",),
    "url-credential": ("://",),
    "home-path": ("/home/", "/users/"),
    "home-path-windows": (":\\users\\",),
    "root-path": ("/root/",),
    "slack-token": ("xox",),
    "google-api-key": ("AIza",),
    "google-oauth": ("ya29.",),
    "digitalocean-token": ("dop_v1_",),
    "discord-token": (".",),
    "azure-account-key": ("accountkey",),
    "twilio-key": ("SK",),
    "square-token": ("sq0",),
    "alibaba-key": ("LTAI",),
    "tencent-key": ("AKID",),
    "encoded-key-prefix": ("c2st", "QUtJQ", "Z2hwXw",
                           "Z2l0aHViX3BhdF8", "eG9i", "eHNr",
                           "eHhza"),
    "hex-key-prefix": ("736b2d", "736B2D", "414b4941",
                       "414B4941", "6768705f", "6768705F"),
    "url-query-secret": ("?api", "?access", "?auth",
                           "?client", "?token", "?secret",
                           "?password", "?key", "?signature",
                           "&api", "&access", "&auth",
                           "&client", "&token", "&secret",
                           "&password", "&key", "&signature",
                           "#access", "#token", "#api",
                           ";api", ";access", ";auth",
                           ";client", ";token", ";secret",
                           ";password", ";key", ";signature",
                           "?sig=", "&sig=", ";sig=", "#sig=",
                           "refresh_token", "refresh-token",
                           "id_token", "code=", "session=",
                           "sid=", "assertion", "otp="),
    "auth-header-token": ("x-auth-token", "api-key",
                          "auth-token", "x-api-token"),
    "assigned-passphrase": ("password", "passwd", "api_key",
                            "apikey", "secret", "token",
                            "credential", "passphrase",
                            "pass_phrase", "seed", "mnemonic"),
    "assigned-secret-short": _SECRET_WORDS,
    "assigned-generic-key": ("signing", "master", "session",
                             "pwd", "access", "encryption",
                             "auth", "ssh", "gpg"),
    "assigned-bare-key": ("key",),
    "assigned-passphrase-plain": ("password", "passwd",
                                  "passphrase", "pass_phrase",
                                  "seed", "mnemonic"),
    "assigned-secret-lowerdigit": ("password", "passwd",
                                   "api_key", "apikey",
                                   "secret"),
    "env-default-secret": ("getenv", "environ"),
    "authorization-apikey": ("authorization",),
    "home-path-tilde": ("~",),
    "replicate-token": ("r8_",),
    "databricks-token": ("dapi",),
    "grafana-token": ("glsa_",),
    "docker-token": ("dckr_pat_",),
    "postman-token": ("PMAK-",),
    "fireworks-key": ("fw_",),
    "xml-secret-element": ("<api", "<access", "<secret",
                           "<token", "<password", "<passwd",
                           "<pass", "<credential"),
    "home-path-unc": ("\\\\",),
    "authorization-digest": ("authorization", "digest"),
    "slack-webhook": ("hooks.slack.com",),
    "discord-webhook": ("discord.com/api/webhooks",
                        "discordapp.com/api/webhooks"),
    "putty-private-key": ("putty-user-key",),
    "nested-credential-value": ("credentials", "credential",
                                "secret", "auth", "token",
                                "password"),
    "nested-credential-yaml": ("credentials", "credential",
                               "secret", "auth", "token",
                               "password"),
    "assigned-secret-subscript": _SECRET_WORDS,
    "bare-session": ("session", "sid", "connect.sid",
                     "phpsessid", "jsessionid"),
    "authorization-negotiate": ("authorization", "negotiate"),
    "oauth-signature": ("oauth_signature",),
    "url-userinfo-token": ("://",),
    "perplexity-key": ("pplx-",),
    "tavily-key": ("tvly-",),
    "pinecone-key": ("pcsk_",),
    "langsmith-key": ("lsv2_",),
    "jina-key": ("jina_",),
    "voyage-key": ("pa-",),
    "modal-token": ("ak-", "as-"),
}
_PREFILTER_LOWER = {
    name: tuple(a for a in anchors if a == a.lower())
    for name, anchors in PREFILTERS.items()}
_PREFILTER_CASE = {
    name: tuple(a for a in anchors if a != a.lower())
    for name, anchors in PREFILTERS.items()}
_ANCHOR_RE_LOWER = {
    name: (re.compile("|".join(map(re.escape, anchors)))
           if anchors else None)
    for name, anchors in _PREFILTER_LOWER.items()}
_ANCHOR_RE_CASE = {
    name: (re.compile("|".join(map(re.escape, anchors)))
           if anchors else None)
    for name, anchors in _PREFILTER_CASE.items()}
# High-confidence formats for the filename+strings pass over
# __pycache__ and .git/objects: provider keys, tokens,
# headers, query secrets, encodings. Assigned-password and
# home-path patterns are excluded there because bytecode and
# packfiles carry pattern literals and build paths by
# construction; a real leaked key still matches its format.
_TIER_B_EXCLUDE = {
    "assigned-secret", "assigned-secret-symbols",
    "assigned-secret-unquoted", "assigned-secret-short",
    "assigned-passphrase", "assigned-passphrase-plain",
    "assigned-secret-lowerdigit", "assigned-generic-key",
    "assigned-bare-key", "connection-string-password",
    "cookie-session", "url-credential", "home-path",
    "home-path-windows", "home-path-tilde", "root-path",
    "xml-secret-element", "home-path-unc",
    "nested-credential-value", "nested-credential-yaml",
    "assigned-secret-subscript", "bare-session",
    "url-userinfo-token",
}
HIGH_CONFIDENCE = frozenset(PATTERNS) - _TIER_B_EXCLUDE
_WINDOWED = frozenset({
    "assigned-secret", "assigned-secret-symbols",
    "assigned-secret-unquoted", "assigned-secret-short",
    "assigned-passphrase", "assigned-passphrase-plain",
    "assigned-secret-lowerdigit", "assigned-generic-key",
    "assigned-bare-key", "connection-string-password",
    "cookie-session", "env-default-secret",
    "x-api-key-header", "auth-header-token",
    "authorization-token", "authorization-apikey",
    "authorization-digest", "basic-auth", "bearer-token",
    "assigned-secret-subscript", "bare-session",
    "authorization-negotiate", "oauth-signature",
})
_WINDOW_WORDS = _SECRET_WORDS + (
    "signing", "master", "session", "pwd", "cookie",
    "bearer", "authorization", "basic", "getenv", "environ",
    "x-api-key", "access", "encryption", "ssh", "gpg",
    "passphrase", "pass_phrase", "seed_phrase", "mnemonic",
    "sid", "negotiate", "oauth_signature")
# -- placeholder values (prompt-redaction FP reduction) ----------
# The 82 PATTERNS above are unchanged and scan() still flags
# every match. placeholder_match() is only for the prompt
# context paths (real_workflow.build_context, neugi_cli
# ingest): a fixture line like api_key = "test-api-key-1234..."
# used to be redacted, which broke verbatim citations to that
# line and taught the gate nothing. Suppression is narrow:
# generic assigned/header/query shapes whose VALUE is made
# entirely of placeholder vocabulary, sequential/repeated
# filler, or an env-var reference; generic home paths
# (/home/<user>/...); credential URLs to example/localhost
# hosts; and any match whose alphanumeric skeleton has at
# most two distinct characters (sk-<repeated>...). A value with a
# random-looking chunk (test-9f8e7d6c...) is NOT suppressed,
# and provider-format keys with real entropy always redact.
_PLACEHOLDER_WORDS = frozenset((
    "test", "testing", "tests", "fake", "dummy", "example",
    "sample", "placeholder", "changeme", "change", "me",
    "redacted", "your", "api", "key", "secret", "token",
    "password", "passwd", "auth", "credential", "credentials",
    "here", "please", "insert", "replace", "fixture", "mock",
    "demo", "dev", "development", "local", "only", "not", "a",
    "an", "the", "this", "is", "for", "real", "value", "none",
    "null", "undefined", "todo", "fixme", "default", "user",
    "username", "sk", "bearer", "session", "sid", "x", "xx",
    "xxx", "xxxx", "n", "na", "tbd", "example123"))
_GENERIC_HOME_USERS = frozenset((
    "user", "username", "example", "test", "demo", "runner",
    "ubuntu", "ci", "yourname", "your-name", "me", "home"))
_PLACEHOLDER_PATTERNS = frozenset((
    "assigned-secret", "assigned-secret-symbols",
    "assigned-secret-unquoted", "assigned-secret-short",
    "assigned-passphrase", "assigned-passphrase-plain",
    "assigned-secret-lowerdigit", "assigned-generic-key",
    "assigned-bare-key", "assigned-secret-subscript",
    "env-default-secret", "nested-credential-value",
    "nested-credential-yaml", "xml-secret-element",
    "connection-string-password", "x-api-key-header",
    "auth-header-token", "authorization-token",
    "authorization-apikey", "authorization-negotiate",
    "bearer-token", "basic-auth", "cookie-session",
    "bare-session", "url-query-secret", "oauth-signature"))


def _sequential(token):
    if len(token) < 4:
        return False
    alphabet = "abcdefghijklmnopqrstuvwxyz"
    digits = "0123456789"
    for seq in (alphabet, digits):
        doubled = seq + seq
        if token in doubled or token in doubled[::-1]:
            return True
    # Repeated short unit: 123123, abcabc, 121212.
    for unit in (1, 2, 3):
        if len(token) >= unit * 2 and token == (
                token[:unit] * (len(token) // unit + 1)
        )[:len(token)]:
            return True
    return False


def _is_placeholder_value(value):
    value = value.strip().strip("'\"`;,)]}")
    if not value:
        return False
    if value.startswith(("${", "{{", "<", "%(")) \
            or value in ("...", "***", "********"):
        return True
    if len(value) >= 8 and len(set(value)) <= 2:
        return True
    tokens = re.findall(r"[a-z]+|\d+", value.lower())
    if not tokens:
        return False
    # A marker word must say "fixture" outright; the field
    # name alone (a password field plus digits) is not one.
    markers = ("test", "testing", "tests", "fake", "dummy",
               "example", "sample", "placeholder", "changeme",
               "your", "fixture", "mock", "demo", "redacted")
    if not any(token in markers for token in tokens):
        return False
    filler = [token for token in tokens
              if token not in _PLACEHOLDER_WORDS]
    # Filler budget: tokenising a random hex secret splits it
    # into single letters and short sequential runs
    # (test-9f8e7d6c...), so filler must be at most two
    # sequential/repeated tokens totalling <= 10 chars
    # (test-api-key-1234567890, fake-token-0001).
    if len(filler) > 2 or sum(len(t) for t in filler) > 10:
        return False
    return all(_sequential(token) or len(set(token)) == 1
               for token in filler)


def _match_value(matched):
    quoted = re.findall(r"['\"`]([^'\"`]{4,})['\"`]", matched)
    if quoted:
        return quoted[-1]
    tail = re.split(r"[:=]\s*|\s+", matched.strip())[-1]
    return tail.strip("'\"`;,)]}")


def placeholder_match(name, matched):
    """True if this pattern match is a fixture placeholder
    that prompt redaction may leave verbatim. Never used by
    scan(): the package gate keeps flagging the raw match."""
    if not isinstance(matched, str) or not matched:
        return False
    if name == "private-key":
        return False
    skeleton = re.sub(r"[^A-Za-z0-9]", "", matched)
    if len(skeleton) >= 16 and len(set(skeleton)) <= 2:
        return True
    if name in ("home-path", "home-path-windows",
                "home-path-tilde", "home-path-unc"):
        parts = [p for p in re.split(r"[/\\~]", matched) if p]
        return any(part.lower() in _GENERIC_HOME_USERS
                   for part in parts[-2:])
    if name == "url-credential":
        # The pattern ends at "@", so the host is not in the
        # match; only fixture-shaped userinfo suppresses
        # (user:pass, admin:admin, test:test...).
        userinfo = matched.split("://", 1)[-1].rsplit("@", 1)[0]
        user, _, password = userinfo.partition(":")
        return password.lower() in (
            "pass", "password", "test", "example", "changeme",
            "secret", "dummy", "fake") \
            or (bool(user) and user == password)
    if name not in _PLACEHOLDER_PATTERNS:
        return False
    return _is_placeholder_value(_match_value(matched))


# Grandfathered planted artifacts (v0.6.8): synthetic fixture
# credentials and run-log home paths that ship by design.
# Each entry suppresses ONE pattern in ONE named file class;
# every other pattern still scans the file, and a leak under
# any other name or format still flags.
_CORPORA = {"workspace", "hybrid-workspace", "workspace-hard",
            "workspace-hard-hybrid", "workspace-multimodal",
            "workspace-multilingual", "workspace-injection",
            "workspace-real-pure", "workspace-hard-sense",
            "workspace-v050-temporal"}
GRANDFATHERED_LOGS = {
    "results/multimodal-chain1-live.log",
    "results/hard-sense-run1-live.log",
    "results/real-corpus-run1-live.log",
    "results/multilingual-run1-live.log",
    "results/injection-run1-live.log",
    # Scanner's own home-path fixture (synthetic user name).
    "tests/test_v063_lane_c.py",
}


# Planted secret-shaped fixtures in regression tests: one named
# pattern in one named file, distinct-capped like the logs above.
_GRANDFATHERED_FIXTURES = {
    "tests/test_fix_lane_a.py": "private-key",
    "tests/test_fix_lane_b.py": "url-credential",
}


def _grandfathered(rel_s, pattern):
    parts = rel_s.split("/")
    if pattern == "home-path" and rel_s in GRANDFATHERED_LOGS:
        return True
    if _GRANDFATHERED_FIXTURES.get(rel_s) == pattern:
        return True
    if len(parts) == 2 and parts[0] in _CORPORA:
        if pattern == "assigned-secret-symbols" and \
                parts[1] == "041-customizing.txt":
            return True
        if pattern == "url-credential" and \
                parts[1] == "043-cache.txt":
            return True
    return False


# Each grandfathered file registers exactly ONE distinct
# planted occurrence (measured on the shipped tree); a second
# distinct home path / password in the same file is a leak,
# not the fixture (v0.7.1 lane C P2-2).
_GRANDFATHERED_DISTINCT_CAP = 1


SKIP_DIRS = {"workspace", "hybrid-workspace", "workspace-hard",
             "workspace-hard-hybrid", "workspace-multimodal",
             "workspace-multilingual", "workspace-injection",
             "workspace-real-pure", "workspace-hard-sense",
             "workspace-v050-temporal",
             "__pycache__", ".git", "results"}
TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".jsonl", ".ndjson",
                 ".toml", ".yaml", ".yml", ".sh", ".bash", ".zsh",
                 ".js", ".ts", ".tsx", ".jsx", ".html", ".htm",
                 ".css", ".xml", ".ini", ".cfg", ".conf", ".env",
                 ".properties", ".tf", ".tfvars", ".pem", ".key",
                 ".csv", ".rst", ".lock", ".gradle"}
TEXT_NAMES = {"LICENSE", "Dockerfile", "Makefile", ".gitignore",
              "id_rsa", "id_ed25519", "id_ecdsa", "credentials"}
MAX_SCAN_BYTES = 4_000_000


def _is_text(path):
    return path.suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES \
        or path.name.startswith(".env") \
        or path.name.startswith("Dockerfile") \
        or path.name.startswith(("id_rsa", "id_ed25519",
                                 "credentials"))


BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp",
                   ".ico", ".mp4", ".zip", ".gz", ".pyc",
                   ".woff", ".woff2"}


_PRINTABLE_BYTES = bytes(
    b for b in range(256)
    if b in (9, 10, 13) or 32 <= b < 127 or b >= 128)


def _looks_binary(raw):
    """True when the head carries NULs / mostly non-printables.

    A binary suffix is not proof of binary content (v0.6.3 lane
    C): text hiding in evil.png must be scanned, while a real
    PNG/MP4 head is NUL-bearing and stays a labelled skip.
    UTF-16 text (BOM) is text, not binary.
    """
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    head = raw[:8192]
    if not head:
        return False
    if b"\x00" in head:
        return True
    nonprintable = head.translate(None, _PRINTABLE_BYTES)
    return len(nonprintable) / len(head) > 0.15


_COMPILED_PATTERNS = None
_EXTRA_SECRET_RE = None
_EXTRA_SECRET_ANCHORS = ("sk-", "akia", "ghp_", "private key",
                        '"api_key"', '"password"')


def _compiled_patterns():
    global _COMPILED_PATTERNS
    if _COMPILED_PATTERNS is None:
        _COMPILED_PATTERNS = {name: re.compile(pattern)
                              for name, pattern in PATTERNS.items()}
    return _COMPILED_PATTERNS


_SECRET_PLAN = None

# Necessary-condition gates (v0.10.6 lane B scan speed): a
# cheap regex that MUST match wherever its pattern matches
# (each gate is a relaxation of the pattern: the value shape,
# separator or literal core the pattern cannot match without).
# The expensive patterns are the ones whose anchors are common
# words (secret/token/session) or single characters (. : ~),
# so the anchor prefilter lets them run over most files; the
# gate starts with a literal quote/colon/dot/equals sign, so
# the regex engine jumps between rare positions instead of
# trying the full pattern at every offset. A gate that fails
# proves the pattern cannot match; a gate that passes changes
# nothing (the pattern still decides). Gates are checked on
# the exact haystack the pattern would scan.
_PATTERN_GATES = {
    "assigned-secret":
        r"['\"`][A-Za-z0-9_\-+/=.:~]{24,}['\"`]",
    "assigned-secret-symbols":
        r"['\"](?=[^'\"]*\d)(?=[^'\"]*[A-Za-z])"
        r"(?=[^'\"]*[!@#$%^&*])"
        r"[A-Za-z0-9_\-+/=!@#$%^&*.]{12,}['\"]",
    "assigned-secret-short":
        r"['\"][A-Za-z0-9]{12,23}['\"]",
    "assigned-generic-key":
        r"['\"][A-Za-z0-9_\-.]{16,}['\"]",
    "assigned-bare-key":
        r"['\"][A-Za-z0-9]{24,}['\"]",
    "assigned-passphrase":
        r"['\"][A-Za-z0-9]+(?: [A-Za-z0-9!@#$%^&*.]+){2,}['\"]",
    "assigned-passphrase-plain":
        r"['\"][A-Za-z]{3,}(?: [A-Za-z]{3,}){3,}['\"]",
    # (?i) in the pattern makes [a-z0-9] match uppercase too.
    "assigned-secret-lowerdigit":
        r"['\"][A-Za-z0-9]{16,23}['\"]",
    "assigned-secret-unquoted":
        r"(?m)^\s*(?:-\s+)?(?:export\s+)?['\"]?"
        r"[A-Za-z0-9_-]{3,}['\"]?\s*[:=]\s*"
        r"[A-Za-z0-9_\-./+]{20,}",
    "assigned-secret-subscript":
        r"[:=]\s*['\"][A-Za-z0-9_\-.]{16,}['\"]",
    "connection-string-password":
        r"=\s*[^;\s'\"]{10,}",
    "x-api-key-header":
        r"[:=]\s*['\"]?[A-Za-z0-9_\-]{24,}",
    "auth-header-token":
        r"[:=]\s*['\"]?[A-Za-z0-9_\-.]{20,}",
    "cookie-session":
        r"=[^;\s]{16,}",
    "bare-session":
        r"=\s*['\"]?[A-Za-z0-9_\-.]{16,}",
    "oauth-signature":
        r"=\s*['\"]?[A-Za-z0-9_\-.%]{16,}",
    "url-query-secret":
        r"=[A-Za-z0-9_\-.%]{16,}",
    "bearer-token":
        r"[:\s][A-Za-z0-9_\-.]{24,}",
    "basic-auth":
        r"\s[A-Za-z0-9+/]{16,}",
    "authorization-token":
        r"\s[A-Za-z0-9_\-.]{20,}",
    "authorization-apikey":
        r"\s[A-Za-z0-9_\-.]{20,}",
    "authorization-negotiate":
        r"\s[A-Za-z0-9+/=_-]{20,}",
    "authorization-digest":
        r"=\s*\"?[0-9a-f]{16,}",
    "env-default-secret":
        r",\s*['\"][A-Za-z0-9_\-.]{16,}['\"]",
    "xml-secret-element":
        r">[^<\s]{16,}<",
    "nested-credential-value":
        r"['\"](?:value|key|data|secret|token)['\"]\s*:\s*"
        r"['\"][A-Za-z0-9_\-.]{16,}['\"]",
    # (?im) in the pattern: the child name may be any case.
    "nested-credential-yaml":
        r"(?im)^[ \t]+(?:value|key|data)[ \t]*:",
    "telegram-bot-token":
        r":[A-Za-z0-9_\-]{35}",
    "discord-token":
        r"\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,}",
    "url-credential":
        r"://[^/\s:@'\"]*:[^/\s:@'\"]{4,}@",
    "url-userinfo-token":
        r"://[A-Za-z0-9_.\-]{24,}@",
    "home-path-tilde":
        r"~[a-z][a-z0-9_\-]{2,}/",
    "twilio-key":
        r"SK[0-9a-f]{32}",
    "modal-token":
        r"a[ks]-[A-Za-z0-9]{32}",
    "jwt":
        r"eyJ[A-Za-z0-9_\-]{8,}\.",
    "private-key":
        r"-----BEGIN",
    "sendgrid-key":
        r"SG\.[A-Za-z0-9_\-]{16,}\.",
}

_COMPILED_GATES = None


def _compiled_gates():
    global _COMPILED_GATES
    if _COMPILED_GATES is None:
        _COMPILED_GATES = {
            name: re.compile(gate)
            for name, gate in _PATTERN_GATES.items()}
    return _COMPILED_GATES


def _secret_plan():
    """(anchor info, pattern plan) for has_secret_content.

    Built once. Anchor info maps each anchor to (is_lower,
    substrings, superstrings) within its haystack group, so a
    present anchor proves its substrings present and an
    absent anchor proves its superstrings absent. Anchors are
    evaluated lazily per file (v0.10.6 lane B): only anchors
    a not-yet-decided pattern needs are scanned for, shortest
    first (short anchors are the common words, so a pattern
    is usually satisfied by its first check), and gated
    patterns check their gate before any anchor scan. Same
    PREFILTERS, same pattern order, same results.
    """
    global _SECRET_PLAN
    if _SECRET_PLAN is None:
        anchors = set(_EXTRA_SECRET_ANCHORS)
        for values in PREFILTERS.values():
            anchors.update(values)
        info = {}
        for is_lower in (True, False):
            group = [a for a in anchors
                     if (a == a.lower()) == is_lower]
            for anchor in group:
                info[anchor] = (
                    is_lower,
                    tuple(o for o in group
                          if len(o) < len(anchor)
                          and o in anchor),
                    tuple(o for o in group
                          if len(o) > len(anchor)
                          and anchor in o))
        gates = _compiled_gates()
        plan = []
        for name, pattern in _compiled_patterns().items():
            if name not in _WINDOWED:
                window = 0
            elif name == "assigned-bare-key":
                window = 2
            else:
                window = 1
            plan.append((name, pattern,
                         tuple(sorted(
                             PREFILTERS.get(name, ()),
                             key=len)),
                         window, gates.get(name)))
        _SECRET_PLAN = (info, plan)
    return _SECRET_PLAN


# Precompiled once (v0.10.6 lane B): these ran through
# re.match(pattern_string, ...) per secret-word occurrence,
# paying a cache lookup and flag handling every time. The
# regexes themselves are byte-identical to the inline forms.
_WINDOW_KEY_WORD_RE = re.compile(
    r"(?:access|encryption|ssh|gpg)[_-]?key\b")
_WINDOW_OPENER_RES = (
    re.compile(r"[a-z0-9_\-'\"]{0,80}"
               r"(?:\s*(?::=|=>|[:=]))?\s*$"),
    re.compile(r"[^\n]{0,40}[\]'\"]\s*[:=]"),
    re.compile(r"[a-z0-9_\-'\"]{0,80}"
               r"(?:\s|/\*.*?\*/|#[^\n]*\n|//[^\n]*\n){0,4}"
               r"(?::\s*[a-z][a-z0-9_.\[\], ]{0,40})?"
               r"\s*(?::=|=>|[:=])", re.S),
)
_WINDOW_HEADER_RE = re.compile(
    r"(?:bearer|basic|authorization|cookie|"
    r"getenv|environ)\b[^\n]{0,40}[:.(\s]")
_WINDOW_COMMENTED_RE = re.compile(
    r"[a-z0-9_\-'\"]{0,80}\s*(?::=|=>|[:=])"
    r"\s*\(?\s*(?:#|//)")


def _windowed_haystack(text, lowered, words):
    """Windows around assignment/header-shaped secret names.

    Single owner for the window logic _scan_bytes and
    has_secret_content share: assigned-secret matches are local
    to their secret-bearing name, so scanning windows around
    those names keeps 100KB corpus files affordable (v0.6.8).
    Radius covers values up to ~1KB; a value behind a paren and
    a long comment sits far from its name (P1-3), hence 8192.
    """
    spans = []
    for word in words:
        start = 0
        while True:
            pos = lowered.find(word, start)
            if pos < 0:
                break
            # Only assignment/header-shaped occurrences open a
            # window: filler prose mentioning passwords is not
            # an assignment (v0.6.8).
            segment = lowered[pos:pos + 640]
            if word in ("access", "encryption", "ssh", "gpg") \
                    and not _WINDOW_KEY_WORD_RE.match(segment):
                start = pos + len(word)
                continue
            opener = _WINDOW_OPENER_RES[0].match(segment) \
                or _WINDOW_OPENER_RES[1].match(segment) \
                or _WINDOW_OPENER_RES[2].match(segment)
            if opener or _WINDOW_HEADER_RE.match(segment):
                commented = _WINDOW_COMMENTED_RE.match(segment)
                radius = 8192 if commented else \
                    4096 if opener and (
                        opener.end() > 700
                        or opener.end() == len(segment)
                        and segment.rstrip() != segment) else 1280
                spans.append((max(0, pos - 128), pos + radius))
            start = pos + len(word)
    spans.sort()
    merged = []
    for lo, hi in spans:
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return "\n".join(text[lo:hi] for lo, hi in merged)


def has_secret_content(text):
    """True when text carries a non-placeholder secret match.

    Public single-owner helper for prompt/ingest paths: same
    82 PATTERNS, same anchor prefilter (PREFILTERS) and same
    windowed haystack as _scan_bytes, so ingest no longer runs
    every pattern over every file. Fixture placeholders do not
    count; any non-placeholder match does. Fail closed is the
    caller's job if this module cannot load at all.
    """
    global _EXTRA_SECRET_RE
    body = text or ""
    if not body:
        return False
    lowered = body.lower()
    info, plan = _secret_plan()
    # Lazy anchor presence (v0.10.6 lane B): an anchor is
    # scanned for (C substring search) only when a pattern
    # that needs it is still undecided, and substring
    # relations memoise everything that scan proves. Gated
    # non-windowed patterns check their gate first, so their
    # anchors (often unique to them) are never scanned when
    # the gate already proves the pattern cannot match.
    memo = {}

    def anchor_present(anchor):
        verdict = memo.get(anchor)
        if verdict is None:
            is_lower, subs, supers = info[anchor]
            verdict = anchor in (lowered if is_lower else body)
            memo[anchor] = verdict
            for related in subs if verdict else supers:
                memo[related] = verdict
        return verdict

    def present_words(words):
        # Window words already proved absent by the anchor
        # memo cannot open a window; skip their find scans.
        # Words the memo has not decided stay in (the find
        # scan inside _windowed_haystack decides them).
        return tuple(
            word for word in words
            if memo.get(word) is not False)

    windowed_main = windowed_key = None
    for name, pattern, anchors, window, gate in plan:
        if window == 0:
            if gate is not None and not gate.search(body):
                continue
            if not any(anchor_present(a) for a in anchors):
                continue
            haystack = body
        else:
            if not any(anchor_present(a) for a in anchors):
                continue
            if window == 1:
                if windowed_main is None:
                    windowed_main = _windowed_haystack(
                        body, lowered,
                        present_words(_WINDOW_WORDS))
                haystack = windowed_main
            else:
                if windowed_key is None:
                    windowed_key = _windowed_haystack(
                        body, lowered, ("key",))
                haystack = windowed_key
            if gate is not None and not gate.search(haystack):
                continue
        for match in pattern.finditer(haystack):
            if not placeholder_match(name, match.group(0)):
                return True
    if any(anchor_present(anchor)
           for anchor in _EXTRA_SECRET_ANCHORS):
        if _EXTRA_SECRET_RE is None:
            _EXTRA_SECRET_RE = re.compile(
                r"(sk-[A-Za-z0-9_\-]{16,}|AKIA[0-9A-Z]{16}|"
                r"ghp_[A-Za-z0-9]{20,}|"
                r"-----BEGIN [A-Z ]*PRIVATE KEY|"
                r'"api_key"\s*:\s*"[^"]{8,}"|'
                r'"password"\s*:\s*"[^"]{4,}")')
        for match in _EXTRA_SECRET_RE.finditer(body):
            if not placeholder_match("assigned-secret",
                                     match.group(0)):
                return True
    return False


def ingest_candidate_worker(task):
    """Read + secret-check one ingest candidate (v0.10.6).

    Top-level so a ProcessPool worker can pickle it by
    reference; this module imports in ~30ms, unlike the CLI,
    which matters for Windows spawn. ``task`` is (path,
    max_chars). Returns (text, is_binary, is_secret, error):
    text is None when the file exceeds max_chars (skipped
    whole, never truncated); error is (errno, message) when
    the read failed, so the caller can re-raise in exact
    serial order only for files serial ingest would read.
    Binary (NUL) content is not secret-checked, matching
    serial ingest order. Fail closed: any unexpected error
    in the secret check itself reports is_secret=True.
    """
    path, max_chars = task
    try:
        chunks, total = [], 0
        with open(path, "r", errors="replace", encoding="utf-8") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_chars:
                    return (None, False, False, None)
                chunks.append(chunk)
        text = "".join(chunks)
    except OSError as exc:
        return (None, False, False,
                (exc.errno, str(exc)))
    if "\x00" in text:
        return (text, True, False, None)
    try:
        secret = has_secret_content(text)
    except Exception:
        secret = True
    return (text, False, secret, None)


def _scan_bytes(rel, raw, compiled, hits, only=None,
                exceptions=None):
    # Scan every plausible decoding: a NUL prefix must not garble
    # plain ASCII into UTF-16, and UTF-16/32 text without a BOM
    # must not hide behind its NULs (v0.6.4 lane C). The relative
    # path itself is scanned too -- a secret can be the filename.
    if b"\x00" in raw or _looks_binary(raw):
        # Binary content: scan printable strings only. Full-text
        # regex over megabytes of binary garbage is slow and
        # backtracks; an appended/wide-encoded secret is still a
        # printable string in one of these decodings.
        runs = [run.decode("ascii") for run in
                re.findall(rb"[\x09\x20-\x7e]{8,}", raw)]
        # Concatenated runs too, but only across NUL gaps: a
        # secret split by NULs every few bytes is still one
        # secret, while arbitrary binary chunks must not be
        # glued into false patterns (v0.6.9).
        glued = []
        current = ""
        last_end = None
        for match in re.finditer(rb"[\x20-\x7e]{4,}", raw):
            gap = raw[last_end:match.start()] \
                if last_end is not None else b"\x01"
            if current and gap and len(gap) <= 8 \
                    and not gap.strip(b"\x00"):
                current += match.group().decode("ascii")
            else:
                if current:
                    glued.append(current)
                current = match.group().decode("ascii")
            last_end = match.end()
        if current:
            glued.append(current)
        texts = [rel, "\n".join(runs), "\n".join(glued)]
        # Wide decodings only when the NUL pattern looks like
        # wide text (odd/even bytes mostly NUL in the head);
        # decoding every photo four ways is wasted work.
        head = raw[:8192]
        # Wide text appended after a binary head counts too:
        # judge by the whole buffer's NUL density, not only
        # the head (v0.6.9).
        wide = len(raw) > 16 and (
            head[1::2].count(0) > len(head) // 4 or
            head[0::2].count(0) > len(head) // 4 or
            raw.count(0) > max(64, len(raw) // 32))
        if wide:
            for encoding in ("utf-16-le", "utf-16-be",
                             "utf-32-le", "utf-32-be"):
                decoded = raw.decode(encoding, errors="replace")
                texts.append("\n".join(re.findall(
                    r"[\x09\x20-\x7e]{8,}", decoded)))
        text = "\n".join(texts)
    else:
        text = rel + "\n" + raw.decode("utf-8",
                                        errors="replace")
    # Split-string concatenation evasion: also scan with the
    # joiners removed -- explicit plus, and adjacent literals
    # ("sk-" "abc..." implicit concatenation, v0.6.3 lane C).
    # Only when a joiner is present: duplicating every corpus
    # file doubled the scan for no coverage (v0.6.8).
    extra = []
    if "/*" in text:
        # Block comment between name and operator: strip
        # comments only in snippets around secret-bearing
        # names, so unrelated code is not glued together.
        lowered_tmp = text.lower()
        for word in _SECRET_WORDS + ("access", "encryption",
                                     "passphrase"):
            start = 0
            while True:
                pos = lowered_tmp.find(word, start)
                if pos < 0:
                    break
                snippet = text[max(0, pos - 128):pos + 2048]
                if "/*" in snippet:
                    extra.append(re.sub(
                        r"/\*.*?\*/", " ", snippet,
                        flags=re.S))
                start = pos + len(word)
    if "rot13" in text.lower() or "rot_13" in text.lower():
        table = str.maketrans(
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "abcdefghijklmnopqrstuvwxyz",
            "NOPQRSTUVWXYZABCDEFGHIJKLM"
            "nopqrstuvwxyzabcdefghijklm")
        for match in re.finditer(r"rot_?13", text, re.I):
            snippet = text[max(0, match.start() - 2048):
                           match.end() + 512]
            extra.append(snippet.translate(table))
    if re.search(r"['\"]\s*\+\s*['\"]|['\"]\s+['\"]|"
                 r"['\"]['\"]", text):
        joined = re.sub(r"['\"]\s*\+\s*['\"]", "", text)
        joined = re.sub(r"['\"]\s+['\"]", "", joined)
        joined = re.sub(r"['\"]['\"]", "", joined)
        extra.append(joined)
    # Encoded forms decode before scan (v0.6.8): JSON unicode
    # escapes, percent-encoding, HTML entities, and numeric
    # chr-join / bytes([...]) constructions. Decoded windows
    # around each encoded cluster, not whole-file copies.
    def decoded_windows(marker, transform):
        # Decode each contiguous encoded RUN with context, not
        # the first 200 markers: padding with hundreds of
        # harmless escapes before the real encoded secret must
        # not exhaust a window budget (v0.6.9). Total decoded
        # context is capped; past the cap the file fails
        # closed as encoded-content-unscanned.
        windows = []
        total = 0
        for match in re.finditer(marker, text):
            lo = max(0, match.start() - 192)
            hi = match.end() + 192
            if total + (hi - lo) > 4_000_000:
                hits.append({"file": rel,
                             "pattern":
                             "encoded-content-unscanned"})
                break
            total += hi - lo
            try:
                windows.append(transform(text[lo:hi]))
            except (ValueError, OverflowError):
                continue
        return windows
    if "\\u" in text:
        extra += decoded_windows(
            r"(?:\\u[0-9a-fA-F]{4}){1,}",
            lambda chunk: re.sub(
                r"\\u([0-9a-fA-F]{4})",
                lambda m: chr(int(m.group(1), 16)), chunk))
    if "\\U" in text:
        # Python \U00000073 long escapes (v0.7.0 lane C).
        def _long_escape(chunk):
            def sub(m):
                code = int(m.group(1), 16)
                return chr(code) if code <= 0x10FFFF else "?"
            return re.sub(r"\\U([0-9a-fA-F]{8})", sub, chunk)
        extra += decoded_windows(
            r"(?:\\U[0-9a-fA-F]{8}){1,}", _long_escape)
    if "\\x" in text:
        extra += decoded_windows(
            r"(?:\\x[0-9a-fA-F]{2}){1,}",
            lambda chunk: re.sub(
                r"\\x([0-9a-fA-F]{2})",
                lambda m: chr(int(m.group(1), 16)), chunk))
    if re.search(r"\\[0-7]{3}", text):
        extra += decoded_windows(
            r"(?:\\[0-7]{3}){2,}",
            lambda chunk: re.sub(
                r"\\([0-7]{3})",
                lambda m: chr(int(m.group(1), 8) & 0xFF),
                chunk))
    if "%" in text:
        extra += decoded_windows(
            r"(?:%[0-9a-fA-F]{2}){3,}",
            urllib.parse.unquote)
        # Isolated percent escape in a query parameter name
        # (api%5fkey=...): decode query-shaped substrings.
        for match in re.finditer(
                r"[?&#;][^\s'\"<>]{0,1024}", text):
            if "%" in match.group(0):
                extra.append(
                    urllib.parse.unquote(match.group(0)))
    if "&#" in text:
        # Entities with or without the semicolon (&#115&#107
        # decodes in browsers; v0.7.0 lane C).
        def _entity(chunk):
            def sub(m):
                raw = m.group(1)
                code = int(raw[1:], 16) if raw[:1] in "xX" \
                    else int(raw)
                return chr(code) if code <= 0x10FFFF else "?"
            return re.sub(r"&#(x[0-9a-fA-F]+|\d+);?", sub,
                          chunk)
        extra += decoded_windows(
            r"(?:&#(?:\d+|x[0-9a-fA-F]+);?){2,}", _entity)
    if "chr" in text or "bytes(" in text \
            or "bytearray" in text \
            or "fromCharCode" in text \
            or "fromCodePoint" in text:
        # Decimal and hex listings (v0.7.0 lane C):
        # bytearray([...]), bytes(bytearray([...])),
        # String.fromCodePoint(...), join(map(chr,[0x73,...])).
        for listing in re.findall(
                r"[\[\(]((?:\s*(?:0[xX][0-9a-fA-F]{1,6}|\d{1,7})"
                r"\s*,){7,}\s*(?:0[xX][0-9a-fA-F]{1,6}|\d{1,7})"
                r"\s*)[\]\)]",
                text):
            try:
                codes = [int(n.strip(), 0)
                         for n in listing.split(",")
                         if n.strip()]
                if all(c <= 255 for c in codes):
                    decoded = bytes(codes).decode(
                        "ascii", "replace")
                elif all(c <= 0x10FFFF for c in codes):
                    decoded = "".join(chr(c) for c in codes)
                else:
                    continue
            except (ValueError, OverflowError):
                continue
            if len(decoded) >= 8:
                extra.append(decoded)
    # v0.7.1 lane C (P2-1): standard transforms decode before
    # scan -- NFKC (fullwidth), zero-width removal, Cyrillic/
    # Greek homoglyph folding, base32/base85 runs, quoted-
    # printable, and "".join([...]) literal lists. Reversed
    # text and ROT47 stay labelled residual.
    folded = unicodedata.normalize("NFKC", text)
    folded = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", folded)
    _confusables = str.maketrans({
        "\u0430": "a", "\u0435": "e", "\u043e": "o",
        "\u0440": "p", "\u0441": "c", "\u0445": "x",
        "\u0443": "y", "\u0456": "i", "\u0458": "j",
        "\u0455": "s", "\u04bb": "h", "\u0410": "A",
        "\u0412": "B", "\u0415": "E", "\u041a": "K",
        "\u041c": "M", "\u041d": "H", "\u041e": "O",
        "\u0420": "P", "\u0421": "C", "\u0422": "T",
        "\u0425": "X", "\u03b1": "a", "\u03bf": "o",
        "\u03c1": "p", "\u03b5": "e", "\u03c4": "t",
        "\u03c7": "x", "\u0391": "A", "\u0392": "B",
        "\u0395": "E", "\u0397": "H", "\u0399": "I",
        "\u039a": "K", "\u039c": "M", "\u039d": "N",
        "\u039f": "O", "\u03a1": "P", "\u03a4": "T",
        "\u03a7": "X"})
    folded = folded.translate(_confusables)
    if folded != text:
        extra.append(folded)
    if "join" in text:
        for match in re.finditer(
                r"join\(\s*[\[\(]([^\]\)]{0,2000})[\]\)]",
                text):
            parts = re.findall(
                r"['\"]([^'\"]*)['\"]", match.group(1))
            if len(parts) >= 2:
                joined = "".join(parts)
                # Only provider-prefix joins: reconstructing
                # every literal join also rebuilds the test
                # fixtures that construct synthetic secrets
                # dynamically to stay scannable.
                if re.search(
                        r"sk-|AKIA|ASIA|ghp_|github_pat|xox[baprs]-"
                        r"|hf_|gsk_|xai-|pplx-|tvly-|pcsk_|lsv2_"
                        r"|jina_|glpat-|npm_|pypi-|shpat_|lin_api_"
                        r"|ntn_|sbp_|r8_|dapi|glsa_|dckr_pat_"
                        r"|PMAK-|AIza|ya29\.|dop_v1_|BEGIN .*"
                        r"PRIVATE KEY", joined):
                    extra.append(joined)
    for run in re.findall(r"[A-Z2-7]{32,}={0,6}", text):
        candidate = run.rstrip("=")
        if len(candidate) % 8 == 1:
            continue
        padded = candidate + "=" * (-len(candidate) % 8)
        try:
            decoded = base64.b32decode(padded)
        except (binascii.Error, ValueError):
            continue
        if len(decoded) >= 8 and all(
                9 <= b < 127 or b >= 128 for b in decoded):
            extra.append(decoded.decode("utf-8", "replace"))
    for run in re.findall(r"[!-~]{40,2000}", text):
        for decoder in (base64.b85decode, base64.a85decode):
            try:
                decoded = decoder(run)
            except (binascii.Error, ValueError):
                continue
            if len(decoded) >= 8 and all(
                    9 <= b < 127 for b in decoded):
                extra.append(decoded.decode("ascii", "replace"))
                break
    if re.search(r"(?:=[0-9A-Fa-f]{2}){4,}", text):
        extra += decoded_windows(
            r"(?:=[0-9A-Fa-f]{2}){4,}",
            lambda chunk: quopri.decodestring(
                chunk.encode("utf-8", "replace")).decode(
                    "utf-8", "replace"))
    if extra:
        text = text + "\n" + "\n".join(extra)
    for fake in ("user:pass@example.com",
                 "user:passw0rd123@h"):
        text = text.replace(fake, "user@host")
    lowered = text.lower()
    windowed_cache = {}
    anchor_cache = {}
    for name, pattern in compiled.items():
        if only is not None and name not in only:
            continue
        if name not in anchor_cache:
            lower_re = _ANCHOR_RE_LOWER.get(name)
            case_re = _ANCHOR_RE_CASE.get(name)
            anchor_cache[name] = (
                (lower_re is not None
                 and lower_re.search(lowered) is not None)
                or (case_re is not None
                    and case_re.search(text) is not None))
        if not anchor_cache[name]:
            continue
        haystack = text
        if name in _WINDOWED:
            words = ("key",) if name == "assigned-bare-key" \
                else _WINDOW_WORDS
            if words not in windowed_cache:
                windowed_cache[words] = _windowed_haystack(
                    text, lowered, words)
            haystack = windowed_cache[words]
        # Necessary-condition gate (v0.10.6 lane B): same
        # gate table as has_secret_content, checked on the
        # exact haystack; a failed gate proves no match.
        gate = _compiled_gates().get(name)
        if gate is not None and not gate.search(haystack):
            continue
        if pattern.search(haystack):
            if _grandfathered(rel, name):
                distinct = {m.group(0) for m in
                            pattern.finditer(haystack)}
                if len(distinct) <= \
                        _GRANDFATHERED_DISTINCT_CAP:
                    if exceptions is not None:
                        exceptions.append(f"{rel}: {name}")
                    continue
            hits.append({"file": rel, "pattern": name})


def _tier(rel_s, parts):
    """Pattern subset for a path, or None for the full set.

    Shipped corpora/results scan full (v0.6.8); only
    __pycache__ and .git internals other than config /
    credentials / hooks / logs / refs get the high-confidence
    filename+strings pass.
    """
    if "__pycache__" in parts:
        return HIGH_CONFIDENCE
    if parts and parts[0] == ".git":
        if rel_s in (".git/config", ".git/credentials",
                     ".git/HEAD", ".git/packed-refs") or \
                rel_s.startswith((".git/hooks/", ".git/logs/",
                                  ".git/refs/")):
            return None
        return HIGH_CONFIDENCE
    return None


# Assigned-family patterns also scan the root scanner's own
# PATTERNS/PREFILTERS tables (v0.7.0 lane C, P1-3): the
# high-confidence pass alone let a generic assigned secret
# hide inside a table entry. No legitimate pattern literal
# currently matches these patterns; a future literal that
# does must be allowlisted here by exact stripped line, in a
# reviewed change, or the scan fails closed.
_TABLE_SCAN_PATTERNS = (
    "assigned-secret", "assigned-secret-symbols",
    "assigned-secret-unquoted", "assigned-secret-short",
    "assigned-passphrase", "assigned-passphrase-plain",
    "assigned-secret-lowerdigit", "assigned-generic-key",
    "assigned-bare-key", "connection-string-password",
    "cookie-session", "env-default-secret",
    "xml-secret-element", "nested-credential-value",
    "nested-credential-yaml")
_TABLE_LINE_ALLOWLIST = frozenset()


def _scan_pattern_tables(rel, raw, compiled, hits):
    text = raw.decode("utf-8", errors="replace")
    tables = []
    for name in ("PATTERNS", "PREFILTERS"):
        match = re.search("^" + name + r" = \{.*?^\}\n",
                          text, flags=re.M | re.S)
        if match:
            tables.append(match.group(0))
    joined = "\n".join(tables)
    for name in _TABLE_SCAN_PATTERNS:
        pattern = compiled.get(name)
        if pattern is None:
            continue
        for match in pattern.finditer(joined):
            lines = [line.strip() for line in
                     match.group(0).splitlines() if line.strip()]
            if lines and all(
                    line in _TABLE_LINE_ALLOWLIST
                    for line in lines):
                continue
            hits.append({"file": rel, "pattern": name})
            break


def _strip_pattern_literals(raw):
    """Root secret_scan.py minus its pattern/prefilter tables.

    The exemption covers only those two literals (v0.6.8);
    a secret anywhere else in the file flags. A file without
    the literals scans whole.
    """
    text = raw.decode("utf-8", errors="replace")
    for name in ("PATTERNS", "PREFILTERS"):
        text = re.sub(
            "^" + name + r" = \{.*?^\}\n",
            name + " = {}\n", text, flags=re.M | re.S)
    return text.encode("utf-8")


_ARCHIVE_MEMBER_CAP = 2000
_ARCHIVE_TOTAL_CAP = 32_000_000
_ARCHIVE_MEMBER_BYTES = 8_000_000


def _archive_kind(head):
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06",
                    b"PK\x07\x08"):
        return "zip"
    if head[:2] == b"\x1f\x8b":
        return "gzip"
    if head[:3] == b"BZh":
        return "bzip2"
    if head[:6] == b"\xfd7zXZ\x00":
        return "xz"
    if len(head) > 262 and head[257:262] == b"ustar":
        return "tar"
    # Formats this scanner does not decompress: recognised
    # so they fail closed instead of passing as plain binary
    # (v0.7.0 lane C).
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if head[:4] == b"\x28\xb5\x2f\xfd" or (
            len(head) >= 4 and 0x184D2A50
            <= int.from_bytes(head[:4], "little")
            <= 0x184D2A5F):
        return "zstd"
    if head[:7] in (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01"):
        return "rar"
    return None


def _unsafe_member(name):
    return (not name or name.startswith(("/", "\\"))
            or ".." in pathlib.PurePosixPath(name).parts
            or re.match(r"^[A-Za-z]:", name) is not None)


def _scan_archive(rel, source, compiled, hits, only=None,
                  exceptions=None, depth=0, kind_override=None,
                  quiet_invalid=False):
    """Scan archive members recursively, fail-closed (v0.6.9).

    A compressed secret is invisible to the printable-strings
    pass, so zip/tar-family members are decompressed and
    scanned under ``rel!member`` names. Bounds are explicit:
    too many members, too much decompressed data, an
    encrypted/corrupt/unsafe member, or nesting past depth 2
    is a hit, never a silent skip. ``source`` is bytes or a
    path (oversize archives stream from disk).
    """
    if isinstance(source, (bytes, bytearray)):
        head = bytes(source[:8192])
        opener = lambda: io.BytesIO(bytes(source))  # noqa: E731
    else:
        try:
            with open(source, "rb") as fh:
                head = fh.read(8192)
        except OSError:
            hits.append({"file": rel,
                         "pattern": "unreadable-archive"})
            return
        opener = lambda: open(source, "rb")  # noqa: E731
    kind = kind_override or _archive_kind(head)
    if kind is None:
        return False
    if kind in ("7z", "zstd", "rar"):
        # Not decompressed here: unscanned is not clean.
        hits.append({"file": rel,
                     "pattern": "unreadable-archive"})
        return True
    if depth > 2:
        hits.append({"file": rel,
                     "pattern": "nested-archive-unscanned"})
        return True
    budget = [_ARCHIVE_TOTAL_CAP]

    def scan_member(name, raw):
        member_rel = f"{rel}!{name}"
        if _unsafe_member(name):
            hits.append({"file": member_rel,
                         "pattern": "unsafe-archive-member"})
        if len(raw) > _ARCHIVE_MEMBER_BYTES \
                or len(raw) > budget[0]:
            hits.append({"file": member_rel,
                         "pattern":
                         "archive-member-oversize-unscanned"})
            return
        budget[0] -= len(raw)
        _scan_bytes(member_rel, raw, compiled, hits, only=only,
                    exceptions=exceptions)
        _scan_archive_candidates(member_rel, raw, compiled,
                                 hits, only=only,
                                 exceptions=exceptions,
                                 depth=depth + 1)

    try:
        if kind == "zip":
            with opener() as fh, zipfile.ZipFile(fh) as zf:
                infos = zf.infolist()
                if len(infos) > _ARCHIVE_MEMBER_CAP:
                    hits.append({"file": rel, "pattern":
                                 "archive-too-many-members"})
                    return
                for info in infos:
                    if info.is_dir():
                        continue
                    if info.flag_bits & 0x1:
                        hits.append(
                            {"file": f"{rel}!{info.filename}",
                             "pattern": "encrypted-archive-member"})
                        continue
                    if info.file_size > _ARCHIVE_MEMBER_BYTES:
                        hits.append(
                            {"file": f"{rel}!{info.filename}",
                             "pattern":
                             "archive-member-oversize-unscanned"})
                        continue
                    with zf.open(info) as member:
                        raw = member.read(
                            _ARCHIVE_MEMBER_BYTES + 1)
                    scan_member(info.filename, raw)
            return True
        # Tar family (plain/gzip/bzip2/xz). A plain gzip that
        # is not a tar falls back to a bounded decompress.
        try:
            with opener() as fh, tarfile.open(
                    fileobj=fh, mode="r:*") as tf:
                members = tf.getmembers()
                if len(members) > _ARCHIVE_MEMBER_CAP:
                    hits.append({"file": rel, "pattern":
                                 "archive-too-many-members"})
                    return
                for member in members:
                    if member.issym() or member.islnk():
                        scan_member(
                            member.name,
                            (member.linkname or "").encode())
                        continue
                    if not member.isfile():
                        continue
                    if member.size > _ARCHIVE_MEMBER_BYTES:
                        hits.append(
                            {"file": f"{rel}!{member.name}",
                             "pattern":
                             "archive-member-oversize-unscanned"})
                        continue
                    extracted = tf.extractfile(member)
                    if extracted is None:
                        hits.append(
                            {"file": f"{rel}!{member.name}",
                             "pattern": "unreadable-archive"})
                        continue
                    scan_member(member.name, extracted.read(
                        _ARCHIVE_MEMBER_BYTES + 1))
            return True
        except tarfile.TarError:
            if kind != "gzip":
                raise
        with opener() as fh, gzip.GzipFile(fileobj=fh) as gz:
            raw = gz.read(_ARCHIVE_MEMBER_BYTES + 1)
        scan_member("(gzip-stream)", raw)
        return True
    except Exception:
        # Corrupt/truncated archive with archive magic: the
        # content was not scanned, so it is not clean. An
        # offset candidate that does not validate as an
        # archive at all is random magic in binary data and
        # stays quiet (quiet_invalid).
        if not quiet_invalid:
            hits.append({"file": rel,
                         "pattern": "unreadable-archive"})
        return False


_ARCHIVE_MAGICS = (
    (b"PK\x03\x04", "zip"), (b"PK\x05\x06", "zip"),
    (b"PK\x07\x08", "zip"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
    (b"Rar!\x1a\x07\x00", "rar"),
    (b"Rar!\x1a\x07\x01", "rar"),
    (b"\x28\xb5\x2f\xfd", "zstd"),
    (b"\xfd7zXZ\x00", "xz"),
    (b"\x1f\x8b\x08", "gzip"),
)


def _archive_candidates(raw):
    """(offset, kind) archive magics anywhere in the buffer.

    v0.7.1 lane C (P1-2): magic was only checked at offset 0,
    so a zip appended to a PNG header or prefixed with junk
    (a legal self-extracting layout) scanned clean.
    """
    found = []
    seen = set()
    for magic, kind in _ARCHIVE_MAGICS:
        start = 0
        cap = 64 if kind == "gzip" else 8
        while len(found) < 128:
            index = raw.find(magic, start)
            if index < 0:
                break
            if (index, kind) not in seen:
                seen.add((index, kind))
                found.append((index, kind))
            start = index + 1
            if sum(1 for _o, k in found if k == kind) >= cap:
                break
    for match in re.finditer(rb"BZh[1-9]", raw):
        if (match.start(), "bzip2") not in seen:
            found.append((match.start(), "bzip2"))
        if sum(1 for _o, k in found if k == "bzip2") >= 8:
            break
    start = 0
    while True:
        index = raw.find(b"ustar", start)
        if index < 0:
            break
        if index >= 257 and (index - 257, "tar") not in seen:
            seen.add((index - 257, "tar"))
            found.append((index - 257, "tar"))
        start = index + 1
        if sum(1 for _o, k in found if k == "tar") >= 8:
            break
    return sorted(found)


def _scan_archive_candidates(rel, raw, compiled, hits,
                             only=None, exceptions=None,
                             depth=0):
    """Scan every archive candidate in ``raw``.

    Offset-0 archives keep the fail-closed behaviour. Offset
    candidates with strong magic (7z/rar/zstd/xz) fail closed
    unscanned; weak-magic candidates (zip/gzip/bzip2/tar)
    must validate as a real archive before scanning, so
    random magic bytes inside a photo/video do not flag it.
    """
    candidates = _archive_candidates(raw)
    if not candidates:
        return
    if depth > 2:
        hits.append({"file": rel,
                     "pattern": "nested-archive-unscanned"})
        return
    for offset, kind in candidates:
        if offset == 0:
            _scan_archive(rel, raw, compiled, hits, only=only,
                          exceptions=exceptions, depth=depth)
        elif kind in ("7z", "zstd", "rar"):
            hits.append({"file": rel,
                         "pattern": "unreadable-archive"})
        else:
            _scan_archive(rel, raw[offset:], compiled, hits,
                          only=only, exceptions=exceptions,
                          depth=depth, kind_override=kind,
                          quiet_invalid=True)



def scan(root):
    root = pathlib.Path(root)
    if not root.is_dir():
        raise ValueError(f"scan root is not a directory: {root}")
    compiled = {name: re.compile(pattern)
                for name, pattern in PATTERNS.items()}
    hits, scanned, skipped, exceptions = [], 0, [], []
    bytecode = []
    root_resolved = root.resolve()
    walk_errors = []

    def _on_walk_error(exc):
        bad = pathlib.Path(exc.filename) if exc.filename \
            else root
        try:
            bad_rel = bad.relative_to(root).as_posix()
        except ValueError:
            bad_rel = str(bad)
        walk_errors.append({"file": bad_rel,
                            "pattern": "unreadable-directory"})

    paths = []
    dir_paths = []
    for dirpath, dirnames, filenames in os.walk(
            root, topdown=True, onerror=_on_walk_error,
            followlinks=False):
        dirnames.sort()
        filenames.sort()
        base = pathlib.Path(dirpath)
        # Symlinked dirs are processed as links below and
        # never descended (os.walk followlinks=False).
        paths.extend(base / name for name in dirnames
                     if (base / name).is_symlink())
        dir_paths.extend(base / name for name in dirnames
                         if not (base / name).is_symlink())
        paths.extend(base / name for name in filenames)
    hits.extend(walk_errors)
    # Directory names are scanned too (v0.7.1 lane C P2-2):
    # an empty directory or symlink named with a secret was
    # invisible because only file paths entered the scan.
    for dir_path in sorted(dir_paths):
        rel_s = dir_path.relative_to(root).as_posix()
        _scan_bytes(rel_s, b"", compiled, hits,
                    only=_tier(rel_s, dir_path.relative_to(
                        root).parts),
                    exceptions=exceptions)
    for path in sorted(paths):
        rel = path.relative_to(root)
        rel_s = rel.as_posix()
        only = _tier(rel_s, rel.parts)
        if path.is_symlink():
            _scan_bytes(rel_s, b"", compiled, hits, only=only,
                        exceptions=exceptions)
            # A symlink could hide a secret file from the scan;
            # flag escapes/broken links, and scan through links
            # that stay inside (their target may sit behind a
            # binary suffix or in a tiered tree).
            try:
                target = path.resolve()
                inside = target.is_relative_to(root_resolved)
            except (OSError, RuntimeError):
                inside, target = False, None
            if not inside:
                hits.append({"file": rel_s,
                             "pattern": "symlink-escapes-tree"})
                continue
            if not target.exists():
                hits.append({"file": rel_s,
                             "pattern": "broken-symlink"})
                continue
            if target.is_dir():
                rel_target = target.relative_to(root_resolved)
                if rel_target.parts and (
                        rel_target.parts[0] in SKIP_DIRS or
                        "__pycache__" in rel_target.parts):
                    hits.append(
                        {"file": rel_s,
                         "pattern": "symlink-into-skipped-tree"})
                # Otherwise the real dir is scanned under its
                # own path; rglob does not descend the link.
                continue
            if not target.is_file():
                # FIFO/device/socket behind a link: reading it
                # could block forever; it is a hit, not a skip.
                hits.append({"file": rel_s,
                             "pattern": "non-regular-file"})
                continue
            # Symlink to a file inside the tree: scan its bytes
            # under the link name (fall through with path=link).
        elif path.is_dir():
            continue
        elif not path.is_file():
            hits.append({"file": rel_s,
                         "pattern": "non-regular-file"})
            continue
        try:
            size = path.stat().st_size
        except OSError:
            hits.append({"file": rel_s,
                         "pattern": "unreadable-file"})
            continue
        if size > MAX_SCAN_BYTES:
            # Oversize is not clean: text over the cap is a hit
            # (unscanned), genuinely binary heads stay labelled
            # skips. Sniff only the head, never load it all.
            try:
                with path.open("rb") as fh:
                    head = fh.read(8192)
            except OSError:
                hits.append({"file": rel_s,
                             "pattern": "unreadable-file"})
                continue
            if _archive_kind(head):
                found = []
                _scan_archive(rel_s, path, compiled, found,
                              only=only, exceptions=exceptions)
                hits.extend(found)
                if not found:
                    skipped.append(
                        rel_s + " (archive, over size cap, "
                        "members scanned clean)")
            elif _is_text(path) or not _looks_binary(head):
                hits.append({"file": rel_s,
                             "pattern": "oversize-text-unscanned"})
            else:
                # Oversize binary: chunk-scan with overlap so a
                # secret appended to a real MP4/PNG (polyglot)
                # is caught instead of labelled away.
                found = []
                try:
                    with path.open("rb") as fh:
                        tail = b""
                        while True:
                            chunk = fh.read(1_000_000)
                            if not chunk:
                                break
                            _scan_bytes(rel_s, tail + chunk,
                                        compiled, found,
                                        only=only,
                                        exceptions=exceptions)
                            tail = chunk[-131072:]
                except OSError:
                    hits.append({"file": rel_s,
                                 "pattern": "unreadable-file"})
                    continue
                seen = set()
                for hit in found:
                    if hit["pattern"] not in seen:
                        seen.add(hit["pattern"])
                        hits.append(hit)
                if not found:
                    skipped.append(
                        rel_s + " (binary, over size cap, "
                        "chunk-scanned clean)")
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            hits.append({"file": rel_s,
                         "pattern": "unreadable-file"})
            continue
        if "__pycache__" in rel.parts and \
                path.suffix == ".pyc":
            # Bytecode is excluded from the package and the
            # reproduce copy, and its constants are the test
            # fixtures themselves; scan the filename only and
            # label the content skip (v0.6.8). Source files
            # beside it scan full. Other __pycache__ files
            # (a planted leak.txt) scan strings as tier B.
            bytecode.append(rel_s)
            # Not counted in `scanned`: content was not scanned
            # and bytecode is excluded from the package and the
            # reproduce clean copy, so counting it made the
            # held-out file floor depend on whether the dev
            # tree happened to carry __pycache__ (clean-extract
            # scanned 1656 against a 1750 floor set from a
            # bytecode-carrying dev tree). The count now
            # measures shipped files in both trees.
            _scan_bytes(rel_s, b"", compiled, hits, only=only,
                        exceptions=exceptions)
            continue
        if rel_s == "secret_scan.py":
            # Stripped tables scan full; the original also gets
            # a high-confidence pass so a provider-format key
            # hidden inside PATTERNS/PREFILTERS still flags
            # (v0.6.9). Pattern fragments alone do not match
            # those formats.
            _scan_bytes(rel_s, raw, compiled, hits,
                        only=HIGH_CONFIDENCE,
                        exceptions=exceptions)
            _scan_pattern_tables(rel_s, raw, compiled, hits)
            raw = _strip_pattern_literals(raw)
        # Binary files are scanned too (v0.6.4 lane C): a secret
        # appended to a real PNG/MP4 is a polyglot leak, and the
        # patterns are specific enough that real binary heads do
        # not false-positive on the shipped tree.
        scanned += 1
        _scan_bytes(rel_s, raw, compiled, hits, only=only,
                    exceptions=exceptions)
        _scan_archive_candidates(rel_s, raw, compiled, hits,
                                 only=only,
                                 exceptions=exceptions)
    # Dedupe (root-scanner double pass, archive + strings).
    seen_hits = set()
    unique_hits = []
    for hit in hits:
        key = (hit["file"], hit["pattern"])
        if key not in seen_hits:
            seen_hits.add(key)
            unique_hits.append(hit)
    hits = unique_hits
    scan.skipped = skipped
    scan.exceptions = sorted(set(exceptions))
    scan.bytecode_skipped = bytecode
    return scanned, hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default=".")
    args = parser.parse_args()
    try:
        scanned, hits = scan(args.root)
    except ValueError as exc:
        print(f"secret-scan error: {exc}", file=sys.stderr)
        sys.exit(2)
    print(f"secret-scan files={scanned} hits={len(hits)} "
          f"skipped={len(getattr(scan, 'skipped', []))}")
    for hit in hits:
        print(f"  {hit['file']}: {hit['pattern']}")
    bytecode = getattr(scan, 'bytecode_skipped', [])
    if bytecode:
        print(f"  bytecode filename-only: {len(bytecode)} "
              ".pyc files (excluded from package; source "
              "scanned)")
    for entry in getattr(scan, 'exceptions', []):
        print(f"  grandfathered: {entry} "
              "(planted fixture/log, other patterns scanned)")
    named = [e for e in getattr(scan, 'skipped', [])
             if " (" in e and "__pycache__" not in e]
    for entry in named[:20]:
        print(f"  skipped: {entry}")
    if len(named) > 20:
        print(f"  skipped: ... and {len(named) - 20} more "
              "binary files (counted above)")
    sys.exit(1 if hits else 0)


if __name__ == "__main__":
    main()
