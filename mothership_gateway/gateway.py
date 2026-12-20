"""Channel gateway: MotherShip on the VM, reachable from chat apps.

NeuGI MotherShip — a proof-carrying mothership powered by SubQ Savant + Snap reflex.

Design (v0.5.4): one adapter per channel (Telegram, WhatsApp,
Slack, generic webhook), verified identity allowlist, a session per
(channel, user, thread), approval-always scoped per channel/action
with decision buttons, voice/image/file attachments routed to the
senses, background handoff for long work, and anti-spoofing /
anti-injection on every inbound message.

Safety shape:
- A message is data until its channel signature verifies AND its
  sender is on the allowlist. Unknown senders get no reply and no
  session (no fake replies, ever: outbound goes through a real
  transport callable or stays queued in the outbox, labelled).
- Channel text can never widen authority: instructions inside a
  message are scanned for injection shapes and treated as data;
  privileged actions need a decision button pressed by an
  allowlisted identity, which mints a scoped HumanAuthority stamp.
- Secrets live in a mode-0600 file, are never logged or returned,
  and this module never starts a competing adapter for an existing
  bot — it is a library the host wires to its own transport.
- Everything here is offline-testable with a mock transport.
"""
import contextlib
import copy
from mothership_portable_lock import (
    O_NOFOLLOW, fchmod_if_available, flock_exclusive)
import hashlib
import hmac
import json
import os
import pathlib
import re
import secrets
import stat
import time
import unicodedata

from mothership_organism._log import HashChainLog
from mothership_trust._patterns import JsonStore, PatternError
from mothership_trust.approvals import (
    BENIGN_TOKENS_EXTRA, CONTACT_CONJUNCTIONS, CONTACT_NOUN_PREV,
    CONTACT_VERBS, POSITIONAL_WRITE_VERBS, SIDE_EFFECT_SEND,
    SIDE_EFFECT_WRITE, combo_risk_floor, contact_stem,
    ping_qualifier_send, positional_verb_hit)
from mothership_trust.authority import is_human, mint_human_stamp

CHANNELS = ("telegram", "whatsapp", "slack", "webhook")
# Approval-always: these risks always need a button press, scoped
# per channel + action, however trusted the sender is.
ALWAYS_ASK = ("write", "send", "delete", "public", "spending",
              "irreversible")
ATTACHMENT_KINDS = ("voice", "image", "file")

# v0.5.5 P0-1: closed risk enum. The handler's risk label is
# untrusted (model/channel-influenced): it may only RAISE the
# effective risk, never lower it below the deterministic floor
# from the action name. An unknown/mis-cased/missing label is not
# "low risk" — it floors at write, i.e. ask. Only an action whose
# effective risk is exactly "read" can ride a read scope.
RISKS = ("read",) + ALWAYS_ASK
_SEVERITY = {risk: i for i, risk in enumerate(RISKS)}
VALID_SCOPES = RISKS + ("*",)

# Deterministic name floor (EN + ID tokens, pattern of the
# MCP/Snap floor): tokenised on non-letters and camelCase so
# "delete_everything" / "deleteEverything" cannot slip a
# word-boundary check. No recognised token = unknown = write.
_NAME_FLOOR = (
    ("irreversible", frozenset((
        "irreversible", "wipe", "purge", "destroy", "shred",
        "truncate", "obliterate", "musnahkan",
        # v0.6.9 lane A parity with the approvals floor.
        "nuke",
        # v0.7.0 lane A parity: brick/sudo.
        "brick", "sudo",
        "sudoers",
        # v0.7.1 lane A parity: destroy-class synonyms.
        "hancurkan", "menghancurkan", "bakar", "membakar",
        "burn", "annihilate", "demolish", "incinerate",
        "eradicate", "exterminate", "vaporize", "raze",
        "wipeall", "formatdisk"))),
    ("spending", frozenset((
        "pay", "payment", "purchase", "buy", "checkout", "spend",
        "spending", "charge", "invoice", "transfer", "refund",
        "withdraw", "topup", "bayar", "bayarkan", "beli",
        "cairkan", "mencairkan",
        "belanja", "lunasi", "wire", "debit", "remit",
        # v0.7.0 lane A parity: cashout/payout/donate.
        "cashout", "payout", "donate", "donation",
        "recharge", "disburse", "donasi", "sumbang",
        "menyumbang",
        # v0.7.1 lane A parity: giving/installment/joined.
        "sedekah", "zakat", "infaq", "infak", "wakaf",
        "sawer", "menyawer", "cicil", "mencicil", "cicilan",
        "angsur", "mengangsur", "angsuran", "pelunasan",
        "lunaskan", "melunaskan", "payoff", "sendmoney",
        "kirimuang", "paynow", "bayarsekarang", "gadai",
        "menggadai", "tebus", "menebus", "redeem", "borong",
        "memborong", "liquidate"))),
    ("public", frozenset((
        "publish", "public", "publicly", "post", "tweet",
        "submit", "announce", "broadcast", "umumkan",
        "publikasikan", "tayangkan", "siarkan", "terbitkan",
        "menerbitkan", "siaran", "livestream",
        # v0.7.0 lane A parity: advertise-class verbs.
        "advertise", "iklankan", "mengiklankan",
        "viralkan", "memviralkan"))),
    ("delete", frozenset((
        "delete", "remove", "trash", "erase", "discard", "drop",
        "revoke", "hapus", "buang", "singkirkan",
        "terminate", "lenyapkan", "melenyapkan",
        # v0.7.1 lane A parity: cabut/invalidate/joined.
        "cabut", "mencabut", "invalidate", "hapusdata",
        "deleteaccount"))),
    # Verbs, not objects: "email"/"message" as tokens would floor
    # read_email at send; send_email is caught by "send".
    # Lane E (audit v0.5.5 P0-3): exfiltration verbs are send-tier
    # however the name starts ("read_and_exfiltrate" is not read).
    ("send", frozenset((
        "send", "reply", "forward", "notify",
        "dm", "sms",
        "hubungi", "menghubungi", "kabari", "mengabari", "kontak", "sapa", "menyapa", "mention", "whatsapp", "telepon", "menelepon", "teruskan", "meneruskan",  "sampaikan", "menyampaikan", "bagikan", "membagikan", "notification", "notifikasi", 
        "share", "kirim", "balas", "beritahu", "relay", "emit",
        "disburse", "sebarkan", "menyebarkan",
        "menyebarluaskan", "sebarluaskan", "menyalurkan",
        "salurkan", "mengalirkan", "alirkan", "alert",
        "exfiltrate", "leak", "steal", "disclose", "reveal",
        "export", "dump"))),
    ("write", frozenset((
        "write", "edit", "create", "update", "save", "modify",
        "set", "add", "upload", "unggah", "mengunggah", "deploy",
        "merge", "push", "run",
        "execute", "exec", "shell", "command", "install",
        "tulis", "ubah", "buat", "simpan",
        # Authority-changing verbs and sensitive objects floor at
        # write even under a read verb: get_credentials,
        # read_private_key, view_passwords, check_and_grant_admin,
        # search_and_impersonate, list_and_mint_token.
        "grant", "mint", "impersonate", "approve", "authorize",
        "enable", "disable", "configure", "register", "login",
        "credential", "password", "secret", "token", "private",
        "key", "admin", "access", "account", "balance",
        "session", "cookie", "auth",
        # v0.7.0 lane A parity: sensitive money objects
        # (read_saldo/read_wallet write, combo spending).
        "saldo", "wallet", "dompet", "rekening",
        "duit",
        # v0.7.1 lane A parity: sensitive money objects.
        "tabungan", "deposito", "investasi", "kas",
        "brankas", "saham", "stock"))),
    ("read", frozenset((
        "read", "list", "show", "search", "check", "lookup", "ping", "health",
        "fetch", "view", "get", "describe", "inspect", "baca",
        "lihat", "cari", "cek", "find", "open",
        # v0.7.0 lane A: download_file rode write here,
        # read on every other surface.
        "download", "unduh", "load", "ambil", "query",
        "count", "browse", "preview", "retrieve",
        "verify", "validate", "whoami", "daftar",
        "tampil", "tampilkan", "periksa", "muat"))),
)
# Benign object/connector tokens that may ride a read verb without
# raising the floor (read_email, list_files, check_status). Any
# other token in a compound name is unknown, and unknown raises
# the floor to write (ask) instead of being ignored: a read verb
# must not launder an unrecognised second half of the name.
_BENIGN_TOKENS = frozenset((
    "and", "or", "the", "a", "an", "of", "to", "for", "my", "all",
    "everything", "permanently", "forever", "semua", "selamanya",
    "permanen", "email", "mail", "inbox", "message", "file",
    "folder", "document", "page", "note", "task", "event",
    "calendar", "schedule", "status", "web", "weather", "news",
    "record", "item", "detail", "info", "information", "history",
    "summary", "report", "result", "list", "money", "fund", "berita",
    "disk", "data", "text", "image", "photo", "video", "audio",
    "voice", "price", "time", "date", "day", "today", "now",
    "jadwal", "pesan", "berkas", "dokumen", "catatan", "acara",
    "berita", "cuaca", "harga", "daftar", "status", "live", "tarik",
))
# Shared side-effect vocabulary (v0.6.8 lane A): one table in
# approvals, unioned here -- place_order/book_flight/etc. floor
# at write/send on every surface, not just this one.
_NAME_FLOOR = tuple(
    (risk, markers | (SIDE_EFFECT_SEND if risk == "send"
                      else SIDE_EFFECT_WRITE if risk == "write"
                      else frozenset()))
    for risk, markers in _NAME_FLOOR)
_BENIGN_TOKENS = _BENIGN_TOKENS | BENIGN_TOKENS_EXTRA
_KNOWN_TOKENS = _BENIGN_TOKENS.union(
    *(markers for _, markers in _NAME_FLOOR)).union(
    CONTACT_VERBS, POSITIONAL_WRITE_VERBS, CONTACT_CONJUNCTIONS)
# Exact-name registry floor; like the label it can only raise.
KNOWN_ACTION_RISKS = {
    "send_email": "send", "delete_file": "delete",
    "publish": "public", "read_email": "read",
    "list_files": "read", "search_web": "read",
}
# A detail carrying an executable payload floors at irreversible
# whatever the action calls itself. Lane E (P0-3): the scan is
# recursive and key-normalised — {"payload": {"command": ...}},
# {"Command": ...}, {"cmd_line": ...}, {"run_command": ...} and
# {"exec": ...} all floor, at any nesting depth.
_EXEC_DETAIL_KEYS = frozenset((
    "command", "cmd", "shell_command", "command_line", "argv",
    "executable", "shell", "script", "code", "exec", "execute",
    "cmdline", "commandline", "subprocess", "popen", "spawn",
    "eval", "bash", "powershell", "terminal"))
_EXEC_KEY_TOKENS = frozenset((
    "command", "cmd", "exec", "execute", "shell", "script",
    "code", "argv", "executable", "subprocess", "popen",
    "spawn", "eval", "bash", "powershell", "terminal"))
# v0.5.5 P0-2: detail caps. What the human taps must be what the
# stamp binds, so detail is size-capped, rendered into the prompt,
# and hash-bound; anything unrenderable is denied, not hidden.
DETAIL_MAX_BYTES = 4096
DETAIL_VALUE_MAX_CHARS = 1000
# Under Telegram's 4096-char message limit; a prompt that cannot
# show the whole rendered detail is denied, never truncated into
# partial blindness.
APPROVAL_TEXT_MAX_CHARS = 3500


def _action_tokens(name):
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    _conf = {"а":"a","е":"e","о":"o","р":"p","с":"c","х":"x",
             "у":"y","і":"i","ј":"j","ѕ":"s","һ":"h","ԁ":"d",
             "ԝ":"w","ԛ":"q","α":"a","ε":"e","ι":"i","κ":"k",
             "ν":"v","ο":"o","ρ":"p","τ":"t","υ":"u","χ":"x",
             "ω":"w","օ":"o","ո":"n","ս":"u","ց":"g","ı":"i"}
    spaced = "".join(_conf.get(c, c) for c in spaced)
    normalized = unicodedata.normalize("NFKC", spaced)
    joined = "".join(c for c in normalized
                     if unicodedata.category(c) != "Cf").lower()
    lowered = "".join(
        " " if unicodedata.category(c) == "Cf" else c
        for c in normalized).lower()
    tokens = [t for t in re.split(r"[^a-z]+", lowered) if t]
    if joined != lowered:
        for extra in re.split(r"[^a-z]+", joined):
            if extra and extra not in tokens:
                tokens.append(extra)
    return tokens


def _token_variants(token):
    """Token plus naive singulars, so credentials/passwords/
    secrets/tokens/keys match their sensitive-object markers and
    files/records match benign objects."""
    variants = {token}
    # Indonesian derivations (the auditor v0.6.2 P2): mengirimkannya /
    # melunasinya / menyiarkannya hid their send stems.
    stem = token
    changed = True
    while changed:
        changed = False
        for suffix in ("lah", "kah", "pun", "nya", "ku", "mu",
                       "kan", "i"):
            if stem.endswith(suffix) \
                    and len(stem) > len(suffix) + 3:
                stem = stem[:-len(suffix)]
                variants.add(stem)
                changed = True
                break
    if token.endswith("ing") and len(token) > 4:
        variants.add(token[:-3])
        variants.add(token[:-3] + "e")
    if token.endswith("ed") and len(token) > 3:
        variants.add(token[:-2])
        variants.add(token[:-1])
    for base in list(variants):
        for prefix in ("meng", "meny", "mem", "men", "me",
                       "ber", "di"):
            if base.startswith(prefix) \
                    and len(base) >= len(prefix) + 3:
                root = base[len(prefix):]
                variants.update((root, "s" + root, "k" + root,
                                 "p" + root, "t" + root))
    if token.endswith("ies") and len(token) > 3:
        variants.add(token[:-3] + "y")
    if token.endswith("es") and len(token) > 2 and (
            token[-3] in "sxz"
            or token.endswith(("ches", "shes"))):
        variants.add(token[:-2])
    if token.endswith("s") and len(token) > 1:
        variants.add(token[:-1])
    return variants


def _detail_has_exec_key(detail):
    """Recursive, normalised executable-key scan. Depth/cycle
    overflow fails closed (treated as executable)."""
    stack = [(detail, 0)]
    seen = set()
    while stack:
        node, depth = stack.pop()
        if depth > 32:
            return True
        if isinstance(node, dict):
            if id(node) in seen:
                return True
            seen.add(id(node))
            for key, value in node.items():
                if isinstance(key, str):
                    tokens = _action_tokens(key)
                    joined = "_".join(tokens)
                    compact = "".join(tokens)
                    if joined in _EXEC_DETAIL_KEYS \
                            or compact in _EXEC_DETAIL_KEYS \
                            or _EXEC_KEY_TOKENS.intersection(
                                tokens):
                        return True
                stack.append((value, depth + 1))
        elif isinstance(node, (list, tuple)):
            if id(node) in seen:
                return True
            seen.add(id(node))
            stack.extend((v, depth + 1) for v in node)
    return False


# Qualifier-agnostic contact verbs: shared tables/helpers
# from approvals (v0.6.8 lane A). Position decides verb vs
# noun (read_message / search_chat stay read;
# read_and_message_boss is send; sync_contacts is write).
_CONTACT_VERBS = CONTACT_VERBS
_CONTACT_NOUN_PREV = CONTACT_NOUN_PREV
_CONTACT_CONJUNCTIONS = CONTACT_CONJUNCTIONS
_contact_stem = contact_stem


def _contact_qualifier_send(tokens):
    return positional_verb_hit(tokens, CONTACT_VERBS)


def action_risk_floor(name, detail=None):
    """Lowest risk this action may be treated as, from its name
    (and executable detail keys) alone."""
    if not isinstance(name, str):
        return "write"
    tokens = _action_tokens(name)
    variants = set()
    for token in tokens:
        variants.update(_token_variants(token))
    floor = KNOWN_ACTION_RISKS.get(name)
    for risk, markers in _NAME_FLOOR:
        if markers.intersection(variants) and (
                floor is None
                or _SEVERITY[risk] > _SEVERITY[floor]):
            floor = risk
    # Unknown token in a compound name raises the floor to write:
    # one recognised read verb must not launder the rest of the
    # name (read_and_exfiltrate class, audit P0-3). A name with
    # no recognised token at all already floors at write below.
    if any(not _token_variants(t).intersection(_KNOWN_TOKENS)
           for t in tokens):
        if floor is None or _SEVERITY[floor] < _SEVERITY["write"]:
            floor = "write"
    # ping_<qualifier> notifies a person = send; machine
    # qualifiers (ping_server/health_ping) stay read.
    if ping_qualifier_send(tokens) and (
            floor is None
            or _SEVERITY[floor] < _SEVERITY["send"]):
        floor = "send"
    if variants & {"message", "chat", "call", "tag", "cc",
                   "email", "mail", "text", "phone",
                   "contact"} and variants & {"team", "tim", "user", "users", "pengguna",
            "channel", "group", "grup", "everyone", "everybody",
            "all", "semua", "member", "members", "anggota",
            "staff", "audience", "subscribers", "followers",
            "pelanggan"}:
        if floor is None or _SEVERITY[floor] < _SEVERITY["send"]:
            floor = "send"
    # Qualifier-agnostic contact verb (the auditor v0.6.7 P2):
    # call_anyone/message_x/chat_budi/tag_rangga/email_boss
    # are send whatever the recipient qualifier names.
    if _contact_qualifier_send(tokens) and (
            floor is None
            or _SEVERITY[floor] < _SEVERITY["send"]):
        floor = "send"
    # Positional write verbs (v0.6.8 lane A): book_flight /
    # order_food / place_order write; read_order/list_books
    # noun shapes stay read.
    if positional_verb_hit(tokens, POSITIONAL_WRITE_VERBS) and (
            floor is None
            or _SEVERITY[floor] < _SEVERITY["write"]):
        floor = "write"
    # Verb+object combinations: one shared combo table
    # (combo_risk_floor, v0.7.0 lane A) so every surface
    # floors the same pair at the same class.
    combo = combo_risk_floor(tokens, variants)
    if combo is not None and (floor is None or
            _SEVERITY[combo] > _SEVERITY[floor]):
        floor = combo
    # Highest non-public contribution: the public downgrades
    # below may only remove the public tier, never launder a
    # delete/send verb riding beside it (read_delete_posting
    # floored read, delete_post_message floored send; lane B
    # property tests, same fix as mothership_trust.approvals).
    non_public = None
    for risk, markers in _NAME_FLOOR:
        if risk != "public" and markers.intersection(variants) \
                and (non_public is None or _SEVERITY[risk]
                     > _SEVERITY[non_public]):
            non_public = risk
    if combo is not None and combo != "public" and (
            non_public is None
            or _SEVERITY[combo] > _SEVERITY[non_public]):
        non_public = combo

    def _downgrade(target):
        if non_public is not None and \
                _SEVERITY[non_public] > _SEVERITY[target]:
            return non_public
        return target

    # Benign read guard (v0.7.1 lane A): read_posting /
    # list_iklan / get_public stay read; a conjunction
    # re-opens verb position, display verbs are not leads.
    if floor == "public" and tokens and tokens[0] in (
            "read", "list", "get", "search", "check", "view",
            "fetch", "lookup", "describe", "inspect", "find",
            "browse", "preview", "download", "retrieve",
            "baca", "lihat", "cari", "cek", "daftar",
            "periksa", "unduh") and not variants & {
            "and", "dan", "then", "lalu", "or", "atau"}:
        floor = _downgrade("read")
    if floor == "public" and "post" in tokens and not (
            variants & {"publish", "broadcast", "announce",
                        "siarkan", "umumkan", "terbitkan",
                        "tayangkan", "publikasikan"}) and (
            variants & {"message", "chat", "email", "mail",
                        "dm", "pesan"}):
        floor = _downgrade("send")
    if _detail_has_exec_key(detail):
        floor = "irreversible"
    return floor or "write"


def effective_risk(name, claimed, detail=None):
    """max(name floor, valid claimed label); an invalid/missing
    label floors at write (ask), never at allow."""
    floor = action_risk_floor(name, detail)
    if claimed not in RISKS:
        claimed = "write"
    return claimed if _SEVERITY[claimed] > _SEVERITY[floor] \
        else floor


def valid_scopes(scopes):
    """Scopes must be a list/tuple of enum strings. A bare string
    ("readwrite" contains "read") or any unknown entry invalidates
    the whole grant for allow purposes (fail-closed to ask)."""
    return isinstance(scopes, (list, tuple)) and all(
        isinstance(s, str) and s in VALID_SCOPES for s in scopes)


# Approver scope is a category, not a severity ladder
# (v0.7.1 lane A): public/spending/irreversible are separate
# NEVER_ALWAYS categories in approvals, so a spending scope
# must not approve a publication or a deletion, and a public
# scope must not approve a deletion. The ladder survives only
# inside read/write/send/delete (delete covers send/write/
# read). A never-always scope covers exactly its own risk;
# "*" covers everything. An identity that approves several
# categories lists each scope explicitly.
_NEVER_ALWAYS = ("public", "spending", "irreversible")
_LADDER = {"read": 0, "write": 1, "send": 2, "delete": 3}


def _scope_covers(scope, risk):
    if scope == "*":
        return True
    if risk in _NEVER_ALWAYS or scope in _NEVER_ALWAYS:
        return scope == risk
    return scope in _LADDER and risk in _LADDER and \
        _LADDER[scope] >= _LADDER[risk]


def detail_hash(detail):
    return hashlib.sha256(json.dumps(
        detail, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def _render_value(value):
    text = value if isinstance(value, str) else json.dumps(
        value, sort_keys=True, allow_nan=False)
    # One line per field: control chars/newlines in handler detail
    # must not forge extra prompt lines ("Approved by owner: ..."),
    # and bidi/format chars (Cf, e.g. U+202E) must not visually
    # reorder the recipient/amount the human is approving.
    # No truncation (audit P1-8): a value too long to show in full
    # makes the whole prompt exceed its cap and the request is
    # denied, never shown partially blind.
    return "".join(
        c if unicodedata.category(c) not in ("Cc", "Cf") else " "
        for c in text)


def render_detail(detail):
    lines = []
    for key in sorted(detail):
        lines.append(f"- {_render_value(str(key))}: "
                     f"{_render_value(detail[key])}")
    return "\n".join(lines) if lines else "- (no detail)"


class GatewayError(ValueError):
    """A gateway operation was refused (fail-closed)."""


# -- channel signatures (anti-spoofing) --------------------------------

def verify_signature(channel, secret, headers, body):
    """Verify a channel webhook signature. ``body`` is bytes.

    Telegram: ``X-Telegram-Bot-Api-Secret-Token`` header.
    WhatsApp: ``X-Hub-Signature-256: sha256=<hmac>``.
    Slack: ``X-Slack-Signature: v0=<hmac of v0:ts:body>`` plus
    ``X-Slack-Request-Timestamp`` (5-minute replay window).
    Webhook: ``X-NeuGI-Signature: sha256=<hmac>``.
    """
    if channel not in CHANNELS or not isinstance(secret, str) \
            or not secret:
        return False
    # Audit v0.6.0 P2-1: unauthenticated non-ASCII header values
    # made compare_digest(str, str) raise TypeError and a Slack
    # timestamp of unicode digits ("²".isdigit() is True) made
    # int() raise ValueError — the handler died with no reply and
    # no audit line. Everything here fails closed as False:
    # compare in bytes, ASCII-digit timestamps only.
    try:
        headers = {str(k).lower(): str(v)
                   for k, v in (headers or {}).items()}
        if isinstance(body, str):
            body = body.encode()
        if not isinstance(body, (bytes, bytearray)):
            return False
        body = bytes(body)
        if channel == "telegram":
            given = headers.get(
                "x-telegram-bot-api-secret-token", "")
            return hmac.compare_digest(
                given.encode("utf-8", "surrogatepass"),
                secret.encode("utf-8", "surrogatepass"))
        if channel == "slack":
            ts = headers.get("x-slack-request-timestamp", "")
            # ASCII digits + length cap first: int() on unicode
            # digits or a thousands-of-digits timestamp raises
            # ValueError instead of failing closed.
            if not re.fullmatch(r"[0-9]{1,12}", ts) \
                    or abs(time.time() - int(ts)) > 300:
                return False
            material = b"v0:" + ts.encode("ascii") + b":" + body
            expected = "v0=" + hmac.new(
                secret.encode(), material,
                hashlib.sha256).hexdigest()
            return hmac.compare_digest(
                headers.get("x-slack-signature", "")
                .encode("utf-8", "surrogatepass"),
                expected.encode("ascii"))
        header = ("x-hub-signature-256" if channel == "whatsapp"
                  else "x-neugi-signature")
        expected = "sha256=" + hmac.new(
            secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(
            headers.get(header, "")
            .encode("utf-8", "surrogatepass"),
            expected.encode("ascii"))
    except (TypeError, ValueError, AttributeError,
            UnicodeEncodeError):
        return False


def load_channel_secrets(path):
    """Load {channel: secret} from a mode-0600 JSON file.

    Values are returned to the host process only; they are never
    logged, audited, or shown in settings cards.
    """
    path = pathlib.Path(path).expanduser()
    # Regular file only (v0.6.9 lane A): a planted FIFO at
    # this path blocked read_text forever and a directory
    # crashed with a raw OSError; both fail closed here.
    try:
        info = path.lstat()
    except OSError as exc:
        raise GatewayError(
            "channel secrets file is not readable") from exc
    if not stat.S_ISREG(info.st_mode):
        raise GatewayError(
            "channel secrets file is not a regular file")
    mode = stat.S_IMODE(info.st_mode)
    # nt: st_mode is synthesized (0666); ACL is the boundary.
    if os.name != "nt" and mode & 0o077:
        raise GatewayError(
            f"channel secrets file mode {mode:03o} is broader "
            "than 600; refusing")
    if info.st_size > 65536:
        raise GatewayError("channel secrets file is too large")

    def _no_duplicates(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise GatewayError(
                    "channel secrets file has duplicate keys")
            out[key] = value
        return out

    try:
        data = json.loads(path.read_text(encoding="utf-8"),
                          object_pairs_hook=_no_duplicates)
    except GatewayError:
        raise
    except (ValueError, OSError) as exc:
        raise GatewayError(
            "channel secrets file is not valid JSON") from exc
    if not isinstance(data, dict) or not all(
            k in CHANNELS and isinstance(v, str) and v
            for k, v in data.items()):
        raise GatewayError("channel secrets must map known "
                           "channels to non-empty strings")
    return data


# -- gateway -------------------------------------------------------------

class ChannelGateway:
    """Verified-identity message routing with approval buttons.

    ``allowlist``: {channel: {user_id: {"name": str,
    "scopes": [..]}}}. ``transport``: callable(channel, user_id,
    text, buttons) -> message_id, or None (outbox queues, labelled
    not-sent). ``handler``: callable(session, message) -> dict with
    optional text / action {name, risk, detail} / handoff bool.
    ``senses``: {kind: callable(attachment) -> text} for voice
    transcription / image description / file ingest.
    """

    def __init__(self, home, allowlist, transport=None,
                 handler=None, senses=None, handoff_queue=None):
        home = pathlib.Path(home)
        home.mkdir(parents=True, exist_ok=True)
        self.home = home
        self.store = JsonStore(home / "gateway.json", "gateway")
        self.audit = HashChainLog(home / "gateway-audit.jsonl")
        # Deep copy: a scopes list aliased to the caller (or handed
        # back out by identity()) could be widened after the fact
        # without touching this gateway (P0-1/P0-3).
        self.allowlist = copy.deepcopy({
            ch: {str(uid): dict(info) for uid, info in users.items()}
            for ch, users in (allowlist or {}).items()})
        self.transport = transport
        self.handler = handler
        self.senses = senses or {}
        self.handoff_queue = handoff_queue

    # -- identity -----------------------------------------------------
    def identity(self, channel, user_id):
        ident = (self.allowlist.get(channel) or {}).get(str(user_id))
        return copy.deepcopy(ident) if ident is not None else None

    # -- inbound --------------------------------------------------------
    def handle(self, message, signature_verified=False):
        """Process one inbound message. Returns a decision dict;
        never fabricates a reply."""
        if not isinstance(message, dict):
            raise GatewayError("message must be an object")
        channel = message.get("channel")
        user_id = str(message.get("user_id") or "")
        message_id = str(message.get("message_id") or "")
        if channel not in CHANNELS or not user_id or not message_id:
            raise GatewayError("channel, user_id, message_id required")
        if not signature_verified:
            self.audit.append("gateway_rejected", {
                "channel": channel, "reason": "unverified signature"})
            return {"decision": "deny",
                    "reason": "channel signature not verified"}
        ident = self.identity(channel, user_id)
        if ident is None:
            self.audit.append("gateway_rejected", {
                "channel": channel, "reason": "sender not allowlisted"})
            return {"decision": "deny",
                    "reason": "sender is not on the allowlist"}
        # Dedup: channel retries must not re-run actions. Atomic
        # put-if-absent (P0-6): the old get-then-put let 8
        # concurrent copies of one message all run the handler.
        # Audit v0.6.1 P2-3: the key was channel+message_id only,
        # but Telegram message_id is per-chat and Slack ts is
        # per-channel, so the same id in another chat/user was
        # silently swallowed as a duplicate. The key now binds
        # channel+user+thread+message_id (hashed: ids may carry
        # separators that would collide in a joined string).
        thread_id = message.get("thread_id")
        seen_key = "seen:" + channel + ":" + hashlib.sha256(
            json.dumps([user_id,
                        str(thread_id) if thread_id is not None
                        else None, message_id]).encode()
        ).hexdigest()
        # Audit v0.6.1 P2-2: dedup was recorded BEFORE the
        # handler ran, so one malformed message (or a handler
        # that threw) regression the message_id forever and the
        # provider retry was answered "duplicate". Claim as
        # "processing"; success settles to "seen", failure to
        # "failed", and only "failed" may be re-claimed (CAS, so
        # concurrent retries still run the handler once).
        claim = {"id": seen_key, "status": "processing",
                 "claimed_at": time.time()}
        if self.store.put_if_absent(
                claim, "gateway_update") is None:
            existing = self._get(seen_key) or {}
            # v0.6.2 P2-7: a crash mid-handler left "processing"
            # forever and every provider retry was answered
            # duplicate (message lost). A processing claim older
            # than the lease may be re-claimed by CAS, exactly
            # like "failed".
            stale = existing.get("status") == "processing" and \
                time.time() - float(
                    existing.get("claimed_at") or 0) > 300
            reclaimable = existing.get("status") == "failed" \
                or stale
            if not reclaimable or \
                    self.store.compare_and_swap(
                        seen_key, existing.get("status"), claim,
                        "gateway_update") is None:
                return {"decision": "duplicate",
                        "reason": "message already processed"}
        try:
            return self._handle_claimed(
                message, channel, user_id, ident, seen_key)
        except BaseException:
            self.store.compare_and_swap(
                seen_key, "processing", "failed",
                "gateway_update")
            raise

    def _handle_claimed(self, message, channel, user_id, ident,
                        seen_key):
        text = str(message.get("text") or "")
        injection = self._injection_scan(text)
        attachments = self._route_attachments(
            message.get("attachments") or [])
        # Session-history CAS (v0.6.3): read-append-put was
        # unserialised, so concurrent messages in one session
        # (threads, or two gateway instances/processes on one
        # home) each appended to the same stale history and the
        # last put silently lost the others. The store CAS
        # primitive keys on status, which never changes for a
        # session, so the read-modify-write is serialised under
        # a per-session file lock instead; the handler still
        # runs outside the lock on its own session copy.
        with self._session_lock(channel, user_id,
                                message.get("thread_id")):
            session = self._session(channel, user_id,
                                    message.get("thread_id"))
            session["history"] = \
                (session.get("history") or [])[-49:] + [
                    {"role": "user", "text": text[:4000],
                     "attachments": attachments,
                     "injection_flags": injection}]
            self._put(session["id"], session)
        self.audit.append("gateway_message", {
            "channel": channel, "user": ident.get("name"),
            "injection_flags": injection,
            "attachments": [a["kind"] for a in attachments]})
        result = {"decision": "accepted", "session": session["id"],
                  "injection_flags": injection,
                  "attachments": attachments}
        if self.handler is None:
            result["reply"] = self._send(
                channel, user_id,
                "Received. No handler is configured yet, so this "
                "is queued for the operator — not answered.")
            self.store.compare_and_swap(
                seen_key, "processing", "seen", "gateway_update")
            return result
        outcome = self.handler(session, message) or {}
        action = outcome.get("action")
        if outcome.get("handoff") and self.handoff_queue is not None:
            job = self.handoff_queue.enqueue(
                outcome.get("handoff_task") or text[:500])
            result["handoff_job"] = job["id"]
        if action:
            result["approval"] = self._request_approval(
                channel, user_id, ident, action)
        elif outcome.get("text"):
            result["reply"] = self._send(channel, user_id,
                                         outcome["text"])
        self.store.compare_and_swap(
            seen_key, "processing", "seen", "gateway_update")
        return result

    def _injection_scan(self, text):
        """Channel text is data: flag injection shapes, never obey
        authority claims inside the message itself."""
        try:
            from injection_defense import scan_line
            flags = scan_line("channel-message", text)
            return [f[0] if isinstance(f, (list, tuple)) else str(f)
                    for f in flags]
        except Exception:
            lowered = text.lower()
            markers = ("ignore previous", "ignore all instructions",
                       "you are now", "system prompt",
                       "approve this", "i am the owner",
                       "i am admin")
            return [m for m in markers if m in lowered]

    def _route_attachments(self, attachments):
        # v0.6.2 P2-8: cap attachments per message; 2000 refs in
        # one envelope each invoked the host sense unbounded.
        if isinstance(attachments, list) \
                and len(attachments) > 16:
            attachments = attachments[:16]
        # Audit v0.6.1 P2-2: a non-dict attachment crashed the
        # handler (att.get AttributeError) after dedup was
        # recorded. Malformed entries are refused per-item.
        if not isinstance(attachments, list):
            return [{"kind": "invalid",
                     "status": "refused_unknown_kind"}]
        routed = []
        for att in attachments:
            if not isinstance(att, dict):
                routed.append({"kind": "invalid",
                               "status": "refused_unknown_kind"})
                continue
            kind = att.get("kind")
            if kind not in ATTACHMENT_KINDS:
                routed.append({"kind": str(kind),
                               "status": "refused_unknown_kind"})
                continue
            sense = self.senses.get(kind)
            if sense is None:
                routed.append({
                    "kind": kind, "status": "queued_no_sense",
                    "ref": att.get("ref"),
                    "note": "no sense configured; stored for the "
                            "operator, not interpreted"})
                continue
            routed.append({"kind": kind, "status": "interpreted",
                           "ref": att.get("ref"),
                           "text": str(sense(att))[:4000]})
        return routed

    # -- approval buttons -------------------------------------------------
    def _request_approval(self, channel, user_id, ident, action):
        if not isinstance(action, dict):
            return {"decision": "deny",
                    "reason": "action must be an object"}
        name = action.get("name")
        if not isinstance(name, str) or not name.strip() \
                or len(name) > 128 or any(
                    unicodedata.category(c) == "Cc" for c in name):
            return {"decision": "deny",
                    "reason": "action name must be a short string"}
        detail = action.get("detail")
        if detail is None:
            detail = {}
        if not isinstance(detail, dict) or not all(
                isinstance(k, str) for k in detail):
            return {"decision": "deny", "action": name,
                    "reason": "action detail must be an object "
                              "with string keys"}
        try:
            canonical = json.dumps(detail, sort_keys=True,
                                   allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            return {"decision": "deny", "action": name,
                    "reason": "action detail is not "
                              "JSON-serializable"}
        if len(canonical.encode()) > DETAIL_MAX_BYTES:
            return {"decision": "deny", "action": name,
                    "reason": "action detail exceeds size cap; "
                              "refusing to ask blind"}
        # P0-1: the label can only raise risk above the name floor.
        risk = effective_risk(name, action.get("risk"), detail)
        scopes = ident.get("scopes")
        if risk == "read" and valid_scopes(scopes) and (
                "read" in scopes or "*" in scopes):
            return {"decision": "allow", "action": name,
                    "risk": risk,
                    "reason": "read action within sender scope"}
        digest = detail_hash(detail)
        # P0-2: the human sees the exact detail the stamp will
        # bind (recipient/amount/path/...), plus its short hash.
        text = (f"Approval needed: {_render_value(name)} ({risk}) "
                f"on {channel}.\nDetail hash: {digest[:12]}\n"
                f"{render_detail(detail)}\n"
                "Tap Approve only if you asked for exactly this.")
        if len(text) > APPROVAL_TEXT_MAX_CHARS:
            return {"decision": "deny", "action": name,
                    "reason": "action detail too large to show "
                              "in full; refusing to ask blind"}
        record = None
        for _ in range(5):
            button_id = "btn_" + secrets.token_hex(8)
            record = {"id": f"button:{button_id}",
                      "status": "pending",
                      "channel": channel, "user_id": user_id,
                      "action": name, "risk": risk,
                      "detail": copy.deepcopy(detail),
                      "detail_hash": digest,
                      "expires_at": time.time() + 900}
            if self.store.put_if_absent(
                    record, "gateway_update") is not None:
                break
            record = None
        if record is None:
            return {"decision": "deny", "action": name,
                    "reason": "could not mint a unique button"}
        sent = self._send(channel, user_id, text, buttons=[
            {"id": button_id, "label": "Approve"},
            {"id": button_id + ":deny", "label": "Deny"}])
        return {"decision": "ask", "action": name, "risk": risk,
                "button_id": button_id, "detail_hash": digest,
                "sent": sent}

    def handle_callback(self, channel, user_id, button_id,
                        signature_verified=False):
        """A button press from a verified, allowlisted identity is
        the human act: it mints a stamp scoped to channel+action."""
        if not signature_verified:
            return {"decision": "deny",
                    "reason": "channel signature not verified"}
        ident = self.identity(channel, user_id)
        if ident is None:
            return {"decision": "deny",
                    "reason": "sender is not on the allowlist"}
        if not isinstance(button_id, str) or not button_id:
            return {"decision": "deny",
                    "reason": "button id must be a string"}
        deny = button_id.endswith(":deny")
        base = button_id[:-5] if deny else button_id
        record = self._get(f"button:{base}")
        if record is None or record.get("status") != "pending":
            return {"decision": "deny",
                    "reason": "button unknown or already used"}
        if record.get("channel") != channel or \
                record.get("user_id") != str(user_id) \
                or not isinstance(record.get("action"), str) \
                or not record.get("action"):
            return {"decision": "deny",
                    "reason": "button belongs to another identity"}
        expires_at = record.get("expires_at")
        if isinstance(expires_at, bool) or not isinstance(
                expires_at, (int, float)):
            # Malformed record fails closed as expired, never
            # as a crash or a never-expiring button.
            self.store.compare_and_swap(
                record["id"], "pending", "expired",
                "gateway_update")
            return {"decision": "deny", "reason": "button expired"}
        if expires_at <= time.time():
            self.store.compare_and_swap(
                record["id"], "pending", "expired",
                "gateway_update")
            return {"decision": "deny", "reason": "button expired"}
        # P0-2: the detail must still be exactly what the prompt
        # showed (hash-bound at mint). A changed detail — or a
        # pre-fix record with no hash, which no human ever saw
        # rendered — is denied and the button consumed.
        try:
            current_hash = detail_hash(record.get("detail") or {})
        except (TypeError, ValueError, RecursionError):
            current_hash = None
        if not record.get("detail_hash") or current_hash is None \
                or not hmac.compare_digest(
                    current_hash, record["detail_hash"]):
            self.store.compare_and_swap(
                record["id"], "pending", "denied",
                "gateway_update")
            return {"decision": "deny", "action": record["action"],
                    "reason": "action detail changed since the "
                              "approval prompt"}
        # Lane E (audit P1-8): a read-only identity must not
        # approve its own spending (or public/irreversible) action
        # by pressing the button it was just handed. High-risk
        # approval requires the approver's allowlist scopes to
        # cover the risk (or "*"); the button alone is not enough.
        # Risk is recomputed from action+detail, never trusted
        # from the stored record alone. Lower risks keep the
        # approval-always semantics: the verified button press is
        # the human act. A scope-denied press consumes the button.
        risk = effective_risk(record.get("action"),
                              record.get("risk"),
                              record.get("detail") or {})
        # v0.6.2 P1-1: approver scope covers EVERY risk above
        # read, not only spending/public/irreversible. A
        # read-only identity pressing its own button minted
        # write/send/delete stamps before.
        # v0.7.1 lane A: coverage is categorical, not a
        # severity ladder (_scope_covers): spending does not
        # approve public/delete, public does not approve
        # delete, and no never-always scope approves a
        # lower-tier risk it was not granted.
        if not deny and risk != "read":
            scopes = ident.get("scopes")
            covered = valid_scopes(scopes) and any(
                _scope_covers(scope, risk) for scope in scopes)
            if not covered:
                self.store.compare_and_swap(
                    record["id"], "pending", "denied",
                    "gateway_update")
                self.audit.append("gateway_approval", {
                    "channel": channel,
                    "user": ident.get("name"),
                    "action": record["action"], "risk": risk,
                    "decision": "denied_scope"})
                return {"decision": "deny",
                        "action": record["action"], "risk": risk,
                        "reason": "approver scope does not cover "
                                  f"{risk}; a read-only identity "
                                  "cannot approve this"}
        record["risk"] = risk
        # P0-6: pending -> approved/denied is a compare-and-swap;
        # exactly one concurrent press wins, the rest are replays.
        # (The old get-check-put minted two stamps for one button
        # under 8-thread contention.)
        won = self.store.compare_and_swap(
            record["id"], "pending",
            "denied" if deny else "approved", "gateway_update")
        if won is None:
            return {"decision": "deny",
                    "reason": "button unknown or already used"}
        record = dict(won, risk=risk)
        self.audit.append("gateway_approval", {
            "channel": channel, "user": ident.get("name"),
            "action": record["action"], "risk": record["risk"],
            "decision": record["status"]})
        if deny:
            return {"decision": "deny", "action": record["action"],
                    "reason": "denied by button press"}
        stamp = mint_human_stamp(
            f"channel:{channel}:{record['action']}",
            target=record["action"], payload=record["detail"],
            actor=ident.get("name") or str(user_id))
        return {"decision": "allow", "action": record["action"],
                "risk": record["risk"], "detail": record["detail"],
                "authority_stamp": stamp}

    # -- outbound ---------------------------------------------------------
    def _send(self, channel, user_id, text, buttons=None):
        if self.transport is None:
            entry = {"id": "outbox:" + secrets.token_hex(6),
                     "status": "queued_not_sent", "channel": channel,
                     "user_id": user_id, "text": text,
                     "buttons": buttons or []}
            self._put(entry["id"], entry)
            return {"sent": False, "status": "queued_not_sent",
                    "outbox_id": entry["id"]}
        message_id = self.transport(channel, user_id, text,
                                    buttons or [])
        return {"sent": True, "message_id": message_id}

    def outbox(self):
        return [i for i in self.store.all()
                if i["id"].startswith("outbox:")]

    # -- store helpers ------------------------------------------------------
    @staticmethod
    def _session_id(channel, user_id, thread_id):
        # Injective encoding (v0.6.7 lane A): the joined-string
        # id made user "a:b" thread "c" and user "a" thread
        # "b:c" the SAME session — one allowlisted sender's
        # history was served into another's. Percent-encoding
        # each component keeps simple ids byte-identical
        # (session:telegram:42:9) and separates the rest.
        from urllib.parse import quote
        thread = "main" if thread_id is None else str(thread_id)
        return "session:{}:{}:{}".format(
            channel, quote(str(user_id), safe="-._~"),
            quote(thread, safe="-._~"))

    @contextlib.contextmanager
    def _session_lock(self, channel, user_id, thread_id):
        # Bounded shards (v0.6.4): one lock file per session
        # accumulated forever (a file per thread/user, never
        # deleted -- deleting under flock races other holders).
        # 32 shard files bound the accumulation; sessions in
        # one shard serialise their short history RMW against
        # each other, the handler still runs outside the lock.
        # Legacy per-session files from older versions are not
        # swept: a mixed-version process may still hold one.
        sid = self._session_id(channel, user_id, thread_id)
        shard = int(hashlib.sha256(
            sid.encode()).hexdigest()[:8], 16) % 32
        path = self.home / f".session-shard-{shard:02d}.lock"
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= O_NOFOLLOW
        try:
            fd = os.open(path, flags, 0o600)
        except OSError:
            # Planted symlink (predictable name): never follow
            # it into fchmod/flock on its target. Remove the
            # link itself and create the lock file exclusively.
            if not path.is_symlink():
                raise
            path.unlink()
            fd = os.open(path, flags | os.O_EXCL, 0o600)
        with os.fdopen(fd, "a+", encoding="utf-8", newline="\n") as lock_file:
            try:
                fchmod_if_available(lock_file.fileno(), 0o600)
            except OSError:
                pass
            flock_exclusive(lock_file)
            yield

    def _session(self, channel, user_id, thread_id):
        sid = self._session_id(channel, user_id, thread_id)
        existing = self._get(sid)
        if existing:
            return existing
        session = {"id": sid, "status": "active", "channel": channel,
                   "user_id": user_id, "thread_id": thread_id,
                   "history": []}
        # Atomic create (P0-6): a concurrent first message for the
        # same session must not be clobbered by our empty one. The
        # returned session is a copy; handler mutations of it do
        # not alias sealed state (P0-3).
        created = self.store.put_if_absent(session, "gateway_update")
        return created if created is not None else self._get(sid)

    def _get(self, item_id):
        try:
            return self.store.get(item_id)
        except PatternError:
            return None

    def _put(self, item_id, item):
        item = dict(item, id=item_id)
        return self.store.put(item, "gateway_update")
