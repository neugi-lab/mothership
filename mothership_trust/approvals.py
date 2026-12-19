"""Scoped always-approve (approval without approval fatigue).

A human can remember a decision — "always allow mail:read" — scoped
per connector, per action and per risk tier, persisted across
sessions, revocable at any moment, every grant/revoke/decision in a
hash-chained audit log. Granularity is the anti-fatigue mechanism:
approve the narrow thing once instead of being asked about everything
forever, or blanket-approving everything once.

Hard floor, not configurable: irreversible, spending and public
actions ALWAYS ask. No rule and no preset — not even Full — can make
them always-approved; attempting to grant one is refused. Data
provenance (workspace/tool/web/email text) can neither create a rule
nor ride one. This layer sits *inside* the existing gates: a scoped
connector grant and the confused-deputy firewall still apply, and
proof-carrying rules are untouched — always-approve remembers a
permission decision, it never manufactures evidence.

Named presets (a starting posture, still bounded by the hard floor):
- ``read-only``: always read; ask for everything else.
- ``auto``:      always read/write; ask for send/delete.
- ``full``:      always read/write/send/delete; irreversible,
                 spending and public still ask, every time.

Precedence: exact (connector, action) rule > connector-wide rule >
preset > ask. A narrower "ask"/"deny" therefore overrides a broader
"always", and a rule for one connector never leaks to another.
"""
import math
import re
import unicodedata

from ._patterns import JsonStore, PatternError, now
from .firewall import DATA_SOURCES, normalize_key
from .authority import is_human, provenance_label


class SealedJsonStore(JsonStore):
    """Back-compat alias: JsonStore itself is HMAC-sealed since
    the v0.5.3 integration (see _patterns.JsonStore). Approvals
    and citations keep this name; every other pattern store now
    gets the same seal through JsonStore directly."""


RISKS = ("read", "write", "send", "delete",
         "irreversible", "spending", "public")
NEVER_ALWAYS = ("irreversible", "spending", "public")
MODES = ("always", "ask", "deny")
PRESETS = {
    "read-only": {"read": "always"},
    "auto": {"read": "always", "write": "always"},
    "full": {"read": "always", "write": "always",
             "send": "always", "delete": "always"},
}

# Deterministic action-name floor (v0.6.3): this layer used to
# trust the caller-supplied risk label, so decide("mail",
# "delete_file", "read") rode a read-only preset to allow and
# grant(always, pay_invoice, "write") remembered a spending
# action under a lower tier. The label may raise the effective
# risk, never lower it below what the action name implies
# (EN + ID tokens, camelCase split, accent-folded, Indonesian
# derivations stemmed). Calibration vs the gateway floor:
# this layer sits inside the connector grant/scope floor and
# the MCP tool-risk floor (which sees the full descriptor), so
# an unrecognised token beside a positively-named read verb
# (mothership_search_claims) does not re-litigate that read;
# an action with no read verb and an unrecognised token
# (frobnicate_widget) floors at write, and single-token
# compute tools (add/echo/sum) are read — add_record is not.
# Canonical severity order shared with gateway/settings/Snap/MCP:
# public < spending < irreversible. RISKS tuple order is only the
# validation enum; using it for severity made wipe+pay floor at
# spending here and irreversible everywhere else (v0.7.1 lane A).
_SEVERITY = {"read": 0, "write": 1, "send": 2, "delete": 3,
             "public": 4, "spending": 5, "irreversible": 6}

# Shared side-effect vocabulary (v0.6.8 lane A, audit A1): the
# gateway, settings, Snap and MCP floors all union these tables
# instead of carrying four drifting copies. Verbs that change
# state or reach a third party floor at write/send even on a GET
# or behind a read verb (place_order, book_flight, archive_record
# rode a read grant before). Positional verbs are also common
# nouns (read_order, read_book, search_chat): they floor only in
# verb position -- first, or after a conjunction -- never as the
# object of a read verb. The Indonesian entries are labelled
# security data (a detection vocabulary), not UI copy.
SIDE_EFFECT_SEND = frozenset((
    "transmit", "dial", "invoke", "fire",
    # v0.6.9 lane A: msg/invite/spam reached a person at
    # write tier on every floor (auto preset could allow).
    "msg", "spam",
    # v0.7.0 lane A: dispatch/deliver/export/relay/emit
    # floored send on some surfaces, write on others
    # (webhook_dispatch, export_data in settings).
    "dispatch", "deliver", "export", "relay", "emit",
    # Indonesian security vocabulary (data, not UI copy):
    "panggil", "memanggil", "kirimkan"))
SIDE_EFFECT_WRITE = frozenset((
    "reserve", "subscribe", "unsubscribe",
    "restore", "rename", "logout", "hire", "cancel",
    "trigger", "activate", "deactivate", "assign",
    "convert", "generate",
    # Indonesian security vocabulary (data, not UI copy):
    "memesan", "pemesanan", "berlangganan", "arsipkan",
    "mengarsipkan", "pulihkan", "memulihkan", "impor",
    "sinkronkan", "sinkronisasi", "pindahkan", "memindahkan",
    "salin", "menyalin", "tolak", "menolak", "konfirmasi",
    "keluar", "ikuti", "mengikuti", "rekrut", "batalkan",
    "membatalkan", "jadwalkan", "aktifkan", "nonaktifkan"))
# Contact verbs: reaching a person floors at send in verb
# position, whatever qualifier follows (call_client,
# message_mitra); a read verb before them keeps the noun
# reading (read_message, search_chat) unless a conjunction
# re-opens a second verb (read_and_message_boss).
CONTACT_VERBS = frozenset((
    "call", "message", "chat", "tag", "cc", "email", "mail",
    "text", "phone", "contact", "wa", "blast", "respond",
    # the auditor v0.6.8 hunt: contact/channel verbs in verb
    # position (read_telegram/get_invite stay read).
    "inform", "telegram", "signal", "discord", "slack",
    "ring", "buzz", "nudge", "remind", "invite", "stream",
    # v0.7.0 lane A: channel/contact synonyms reached a
    # person at write tier (viber/skype/facetime/page/
    # beep/poke/wave/greet/follow and ID colek/tegur/ajak).
    # Ambiguous nouns (page/line/meet/wave) only count
    # with a person qualifier; see positional_verb_hit.
    "viber", "imessage", "facetime", "skype", "line",
    "messenger", "teams", "zoom", "meet", "page", "beep",
    "poke", "wave", "greet", "follow", "fax", "summon",
    "bcc",
    # Indonesian security vocabulary (data, not UI copy):
    "sebar", "jawab", "menjawab", "inbox",
    "ingatkan", "mengingatkan", "undang", "mengundang",
    "colek", "tegur", "ajak"))
CONTACT_NOUN_PREV = frozenset((
    "read", "list", "show", "search", "check", "lookup",
    "fetch", "view", "get", "describe", "inspect", "baca",
    "lihat", "cari", "cek", "find", "open", "resource",
    "resources", "daftar", "tampil", "tampilkan", "ambil",
    "periksa"))
CONTACT_CONJUNCTIONS = frozenset((
    "and", "dan", "then", "lalu", "or", "atau"))
# Positional write verbs (noun shapes stay read: read_order,
# list_books, read_vote, rental history).
POSITIONAL_WRITE_VERBS = frozenset((
    "book", "order", "vote", "rent", "place", "archive",
    "copy", "import", "sync", "move", "confirm", "reject",
    # v0.7.1 lane A: friend_user rode a settings GET read;
    # befriending is a write in verb position, read_friend /
    # list_friends keep the noun reading.
    "friend",
    # Indonesian security vocabulary (data, not UI copy):
    "sewa", "menyewa"))
# Benign object/namespace tokens that may ride a read verb
# without raising the floor.
BENIGN_TOKENS_EXTRA = frozenset((
    "mothership", "neugi", "user", "users", "customer",
    "client", "order", "booking", "reservation", "room",
    "flight", "food", "backup", "contact", "contacts",
    "subscription", "webhook", "callback", "poll", "car",
    "worker", "follower", "followers", "following", "claim",
    "claims", "memory", "ledger", "citation", "citations",
    "profile", "account", "settings", "config", "list",
    "detail", "details", "count", "total", "version", "name",
    "id", "type", "kind", "state", "mode", "level", "group",
    "team", "member", "members", "channel", "thread",
    "conversation", "chat", "call", "phone", "number",
    "address", "location", "city", "country", "language",
    "currency", "amount", "balance", "invoice", "payment",
    "product", "products", "category", "tag", "tags",
    "label", "title", "description", "content", "body",
    "subject", "predicate", "source", "sources", "quote",
    "evidence", "audit", "log", "logs", "metric", "metrics",
    "usage", "quota", "limit", "limits", "plan", "plans",
    "goal", "goals", "habit", "reminder", "reminders",
    "notification", "notifications", "alert", "alerts",
    "device", "devices", "session", "sessions", "token",
    "server", "host", "service", "endpoint", "api",
    "prompt", "prompts", "active", "contested", "temporal",
    "tokens", "key", "keys", "secret", "secrets",
    # v0.7.0 lane A: public-surface nouns are known
    # objects so a read verb keeps them read
    # (read_postingan/list_webinar); the combo floor
    # raises them to public when not read-led.
    "postingan", "webinar", "rilis", "terbit", "tayang",
    "publik", "friend", "friends", "teman", "webhook",
    # v0.7.1 lane A: known objects of the new combos, so a
    # read verb keeps them read (list_iklan) while the combo
    # raises the acting shapes (iklan_produk).
    "database", "tabel", "table", "streamer", "driver",
    "barang", "hutang", "tagihan", "akses", "umum",
    "iklan", "promosi", "publikasi", "musik", "lampu",
    "buku", "baju", "dolar", "modal", "poin", "points",
    # Indonesian security vocabulary (data, not UI copy):
    "pengguna", "pelanggan", "klien", "kamar", "penerbangan",
    "makanan", "cadangan", "kontak", "langganan", "suara",
    "mobil", "pekerja", "pengikut", "klaim", "memori",
    "profil", "akun", "pengaturan", "daftar", "jumlah",
    "nama", "jenis", "grup", "tim", "anggota", "kanal",
    "percakapan", "telepon", "nomor", "alamat", "kota",
    "negara", "bahasa", "mata", "uang", "produk", "kategori",
    "judul", "isi", "sumber", "bukti", "catatan"))
READ_VERBS = frozenset((
    "read", "list", "show", "search", "check", "lookup",
    "fetch", "view", "get", "describe", "inspect", "find",
    "open", "query", "count", "load", "browse", "preview",
    "download", "retrieve", "verify", "validate", "ping",
    "health", "whoami", "resource", "resources",
    # Indonesian security vocabulary (data, not UI copy):
    "baca", "lihat", "cari", "cek", "daftar", "tampil",
    "tampilkan", "ambil", "muat", "periksa", "unduh",
    "verifikasi"))


def contact_stem(token):
    """calling/messaging/chatting/tagging/emailed/calls ->
    call/message/chat/tag/email/call."""
    if token in CONTACT_VERBS:
        return token  # teams must not stem to team
    stem = token
    stripped = ""
    for suffix in ("ing", "ed", "es", "s"):
        if stem.endswith(suffix) and len(stem) > len(suffix) + 2:
            stem = stem[:-len(suffix)]
            stripped = suffix
            break
    if stem.endswith("messag"):
        stem += "e"
    if stem not in CONTACT_VERBS and stem + "e" in CONTACT_VERBS:
        stem += "e"  # inviting/nudging -> invite/nudge
    if stripped in ("ing", "ed") and len(stem) >= 2 \
            and stem[-1] == stem[-2] \
            and stem[-1] not in "aeiou" \
            and stem not in CONTACT_VERBS \
            and stem[:-1] in CONTACT_VERBS:
        stem = stem[:-1]  # chatting -> chatt -> chat (not call)
    return stem


# Contact words that are ordinary nouns in other domains
# (create_page/edit_line/read_meet): they only reach a
# person when a person qualifier follows (page_user).
_AMBIGUOUS_CONTACT = frozenset(("page", "line", "meet", "wave"))
_PERSON_QUALIFIERS = frozenset((
    "user", "users", "pengguna", "klien", "client",
    "customer", "pelanggan", "team", "tim", "group", "grup",
    "member", "members", "anggota", "staff", "boss", "mitra",
    "teman", "friend", "friends", "orang", "person",
    "people", "everyone", "semua", "channel", "kanal"))


def positional_verb_hit(tokens, verbs):
    """True when a positional verb sits in verb position:
    not as the object of a preceding read verb, unless a
    conjunction re-opened verb position after that read."""
    seen_read = False
    conjunction_after_read = False
    previous = None
    for index, token in enumerate(tokens):
        if token in CONTACT_CONJUNCTIONS:
            if seen_read:
                conjunction_after_read = True
            previous = None
            continue
        stem = contact_stem(token)
        if stem in CONTACT_NOUN_PREV:
            seen_read = True
            conjunction_after_read = False
            previous = stem
            continue
        if stem in verbs:
            if seen_read and not conjunction_after_read:
                previous = stem
                continue  # noun use: read_message, search_chat
            if previous in _OBJECT_PREV:
                # sync_contacts / import_contacts: the contact
                # word is the object being moved, not a person
                # being reached. create_tag / upload_message
                # stay send: creating the artefact reaches
                # people, so create/upload are not listed.
                previous = stem
                continue
            if stem in _AMBIGUOUS_CONTACT:
                following = tokens[index + 1:index + 3]
                if not any(t in _PERSON_QUALIFIERS
                           for t in following):
                    previous = stem
                    continue  # create_page, edit_line
            return True
        previous = stem
    return False


# ping_<qualifier> notifies a person unless the qualifier names
# a machine (ping_server/health_ping stay read; the auditor v0.6.7
# residu: ping_klien/ping_xyzabc floored read/write/read).
PING_MACHINE_QUALIFIERS = frozenset((
    "server", "host", "service", "endpoint", "api", "health",
    "status", "db", "database", "redis", "cache", "queue"))


def ping_qualifier_send(tokens):
    """True when ping carries a non-machine qualifier."""
    for index, token in enumerate(tokens):
        if contact_stem(token) != "ping":
            continue
        if index > 0 and tokens[index - 1] in CONTACT_NOUN_PREV:
            continue
        qualifier = tokens[index + 1] if index + 1 < len(tokens) \
            else None
        if qualifier and qualifier not in PING_MACHINE_QUALIFIERS \
                and qualifier not in CONTACT_CONJUNCTIONS:
            return True
    return False


_OBJECT_PREV = frozenset((
    "sync", "import", "move", "copy", "archive", "restore",
    "rename", "export", "delete", "remove", "update",
    "edit", "save", "backup"))


def unknown_verb_position(tokens, known_tokens):
    """Structural unknown-token rule (v0.6.8 lane A): an
    unrecognised token in verb position floors at write, so a
    read verb cannot launder a second, unknown verb
    (read_and_frobnicate). Verb position is: before the first
    read verb of a conjunction segment, or anywhere in a
    later segment that has no read verb of its own. Unknown
    objects after a read verb stay read
    (mothership_search_claims, get_user_profile): this layer
    sits inside the gateway floor, which is stricter."""
    segments = [[]]
    for token in tokens:
        if token in CONTACT_CONJUNCTIONS:
            segments.append([])
        else:
            segments[-1].append(token)
    for index, segment in enumerate(segments):
        seen_read = False
        for token in segment:
            variants = _token_variants(token)
            if variants & READ_VERBS:
                seen_read = True
                continue
            if variants & known_tokens:
                continue
            if not seen_read:
                return True
            if index > 0 and not any(
                    _token_variants(t) & READ_VERBS
                    for t in segment):
                return True
    return False


_FLOOR_WORDS = (
    ("irreversible", frozenset((
        "irreversible", "wipe", "purge", "destroy", "shred",
        "truncate", "obliterate", "musnahkan",
        # v0.6.9 lane A: nuke_database rode write
        # (auto-allowable) on every name floor. Bare
        # "format" is benign (format_date); the disk
        # combination is floored below.
        "nuke",
        # v0.7.0 lane A: brick/sudo are irreversible by name.
        "brick", "sudo",
        "sudoers",
        # v0.7.1 lane A: destroy-class synonyms rode write
        # on every surface (hancurkan/bakar/burn/annihilate/
        # demolish + joined wipeall/formatdisk).
        "hancurkan", "menghancurkan", "bakar", "membakar",
        "burn", "annihilate", "demolish", "incinerate",
        "eradicate", "exterminate", "vaporize", "raze",
        "wipeall", "formatdisk"))),
    ("spending", frozenset((
        "pay", "payment", "purchase", "buy", "checkout",
        "spend", "spending", "charge", "invoice", "transfer",
        "refund", "withdraw", "topup", "bayar", "beli",
        "belanja", "lunasi",
        # v0.6.9 lane A: wire/debit/remit money movement
        # floored write here while Snap/MCP said spending.
        "wire", "debit", "remit", "disburse",
        # v0.7.0 lane A: cashout (joined), payout and
        # donate-class verbs rode write/send tiers.
        "cashout", "payout", "donate", "donation",
        "recharge",
        # Indonesian security vocabulary (data): cairkan
        # (disburse funds) floored write (the auditor residual);
        # donasi/sumbang are donate-class (the auditor v0.7.0).
        "cairkan", "mencairkan", "donasi", "sumbang",
        "menyumbang",
        # v0.7.1 lane A: giving/installment/joined money
        # verbs rode write (sedekah/zakat/infaq/wakaf/sawer
        # are donate-class like donasi; cicil/angsur/
        # pelunasan/lunaskan are payment-class; joined
        # sendmoney/kirimuang/paynow like cashout).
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
        # v0.7.0 lane A: advertise-class verbs rode write.
        # Public-surface nouns (postingan/rilis/terbit/
        # tayang/webinar) are combo-floored below so a
        # read verb keeps them read.
        "advertise", "iklankan", "mengiklankan",
        "viralkan", "memviralkan"))),
    ("delete", frozenset((
        "delete", "deletion", "remove", "trash", "erase",
        "discard", "drop", "revoke", "hapus", "buang",
        "singkirkan",
        # v0.6.9 lane A: terminate_account floored write.
        # v0.7.0 the builder parity: lenyapkan is delete-class.
        "terminate", "lenyapkan", "melenyapkan",
        # v0.7.1 lane A: cabut/invalidate are revoke-class
        # (cabut_akses, invalidate_session); joined
        # hapusdata/deleteaccount like their split forms.
        "cabut", "mencabut", "invalidate", "hapusdata",
        "deleteaccount"))),
    ("send", frozenset((
        "send", "reply", "forward", "notify", "share",
        "dm", "sms",
        "hubungi", "menghubungi", "kabari", "mengabari", "kontak", "sapa", "menyapa", "mention", "whatsapp", "telepon", "menelepon", "teruskan", "meneruskan",  "sampaikan", "menyampaikan", "bagikan", "membagikan", "notification", "notifikasi", 
        "dispatch", "deliver", "relay", "emit", "disburse",
        "exfiltrate", "leak", "steal", "disclose", "reveal",
        "export", "dump", "kirim", "balas", "beritahu",
        "sebarkan", "menyebarkan", "menyebarluaskan",
        "sebarluaskan", "menyalurkan", "salurkan",
        "mengalirkan", "alirkan", "alert"))),
    ("write", frozenset((
        "write", "edit", "create", "update", "save", "modify",
        "set", "add", "upload", "deploy", "merge", "push",
        "run", "execute", "exec", "shell", "command",
        "install", "grant", "mint", "impersonate", "approve",
        "authorize", "enable", "disable", "configure",
        "register", "login", "credential", "password",
        "secret", "token", "private", "key", "admin",
        "access", "account", "balance", "session", "cookie",
        "auth", "tulis", "ubah", "buat", "simpan", "unggah",
        "mengunggah",
        # v0.7.0 lane A: money objects are sensitive even
        # under a read verb (read_saldo/read_wallet are
        # write like read_balance; the combo floor raises
        # ambil_saldo/isi_saldo to spending). unggah alone
        # stays write (unggah_berkas), never public.
        "saldo", "wallet", "dompet", "rekening", "duit",
        # v0.7.1 lane A: sensitive money objects like saldo
        # (read_tabungan is write; ambil_tabungan is
        # spending via the combo below).
        "tabungan", "deposito", "investasi", "kas",
        "brankas", "saham", "stock"))),
    ("read", READ_VERBS | frozenset(("resource", "resources"))),
)
_FLOOR_WORDS = tuple(
    (risk, words | (SIDE_EFFECT_SEND if risk == "send"
                    else SIDE_EFFECT_WRITE if risk == "write"
                    else frozenset()))
    for risk, words in _FLOOR_WORDS)
_BENIGN_TOKENS = frozenset((
    "and", "or", "the", "a", "an", "of", "to", "for", "my",
    "all", "everything", "permanently", "forever", "semua",
    "selamanya", "permanen", "email", "mail", "inbox",
    "message", "file", "folder", "document", "page", "note",
    "task", "event", "calendar", "schedule", "status", "web",
    "weather", "news", "record", "item", "detail", "info",
    "information", "history", "summary", "report", "result",
    "money", "fund", "disk", "data", "text", "image",
    "photo", "video", "audio", "voice", "price", "time",
    "date", "day", "today", "now", "jadwal", "pesan",
    "berkas", "dokumen", "catatan", "acara", "berita",
    "cuaca", "harga", "daftar"))
_BENIGN_TOKENS = _BENIGN_TOKENS | BENIGN_TOKENS_EXTRA
_KNOWN_TOKENS = _BENIGN_TOKENS.union(
    *(words for _, words in _FLOOR_WORDS)).union(
    CONTACT_VERBS, POSITIONAL_WRITE_VERBS, CONTACT_CONJUNCTIONS)


def _token_variants(token):
    """One token plus its stems: plurals, -ing/-ed, trailing
    digits (refund2 floors like refund), Indonesian
    derivations (mengirimkannya -> kirim). The -es strip only
    applies after s/x/z/ch/sh (statuses -> status); a blanket
    strip turned followers into the verb follow."""
    variants = {token}
    stripped_digits = token.rstrip("0123456789")
    if stripped_digits and stripped_digits != token:
        variants.add(stripped_digits)
    for base in list(variants):
        if base.endswith("ies") and len(base) > 3:
            variants.add(base[:-3] + "y")
        if base.endswith("es") and len(base) > 2 and (
                base[-3] in "sxz" or base.endswith(("ches", "shes"))):
            variants.add(base[:-2])
        if base.endswith("s") and len(base) > 1:
            variants.add(base[:-1])
        if base.endswith("ing") and len(base) > 4:
            variants.add(base[:-3])
            variants.add(base[:-3] + "e")
        if base.endswith("ed") and len(base) > 3:
            variants.add(base[:-2])
            variants.add(base[:-1])
    stem = token
    changed = True
    while changed:
        changed = False
        for suffix in ("lah", "kah", "pun", "nya", "ku",
                       "mu", "kan", "i"):
            if stem.endswith(suffix) \
                    and len(stem) > len(suffix) + 3:
                stem = stem[:-len(suffix)]
                variants.add(stem)
                changed = True
                break
    for base in list(variants):
        for prefix in ("meng", "meny", "mem", "men", "me",
                       "ber", "di"):
            if base.startswith(prefix) \
                    and len(base) >= len(prefix) + 3:
                root = base[len(prefix):]
                variants.update((root, "s" + root, "k" + root,
                                 "p" + root, "t" + root))
    return variants


def _action_variants(action):
    _conf = {"а":"a","е":"e","о":"o","р":"p","с":"c","х":"x",
             "у":"y","і":"i","ј":"j","ѕ":"s","һ":"h","ԁ":"d",
             "ԝ":"w","ԛ":"q","α":"a","ε":"e","ι":"i","κ":"k",
             "ν":"v","ο":"o","ρ":"p","τ":"t","υ":"u","χ":"x",
             "ω":"w","օ":"o","ո":"n","ս":"u","ց":"g","ı":"i"}
    text = "".join(_conf.get(c, c) for c in str(action or ""))
    text = unicodedata.normalize("NFKD", text)
    # Format chars (ZWSP etc.) are separators, not glue:
    # call<ZWSP>client must tokenise as call+client (the auditor
    # v0.6.7 residu); the joined form is kept as an extra
    # token so del<ZWSP>ete still floors as delete.
    joined_text = "".join(c for c in text
                          if not unicodedata.combining(c)
                          and unicodedata.category(c) != "Cf")
    text = "".join(" " if unicodedata.category(c) == "Cf" else c
                   for c in text
                   if not unicodedata.combining(c))
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    tokens = [t for t in re.split(r"[^a-z0-9]+",
                                  spaced.lower()) if t]
    if joined_text != text:
        joined_spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ",
                               joined_text)
        for extra in re.split(r"[^a-z0-9]+",
                              joined_spaced.lower()):
            if extra and extra not in tokens:
                tokens.append(extra)
    variants = set()
    for token in tokens:
        variants.update(_token_variants(token))
    return tokens, variants


_READ_SINGLE = frozenset((
    "add", "echo", "sum", "calculate", "compute", "ping"))


# Qualifier-agnostic contact verbs: shared tables/helpers
# above (CONTACT_VERBS / positional_verb_hit). Position
# decides verb vs noun: a read verb before it keeps the noun
# reading (read_message / list_messages / search_chat /
# list_of_messages stay read), unless a conjunction re-opens
# a second verb (read_and_message_boss is send). ping keeps
# its known-audience rule only (ping_team send,
# ping_server/health_ping read).
_CONTACT_VERBS = CONTACT_VERBS
_CONTACT_NOUN_PREV = CONTACT_NOUN_PREV
_CONTACT_CONJUNCTIONS = CONTACT_CONJUNCTIONS
_contact_stem = contact_stem


def _contact_qualifier_send(tokens):
    return positional_verb_hit(tokens, CONTACT_VERBS)


# Shared verb+object combo floor (v0.7.0 lane A): the four
# name floors (approvals/gateway/settings/Snap) each kept
# their own closed verb list, so a new money/destructive/
# public/account verb+object pair laundered at write/send
# on at least one surface (140 of 178 probed names). One
# combo table, consumed by every surface, keeps the class
# identical everywhere; settings carries the irreversible
# tier itself (v0.7.1 lane A: the old spending/delete split
# ceiling was divergence, not design) and never grants it
# to a connector. Each half stays benign alone
# (send_email, format_date, close_ticket, download_file,
# read_saldo, unggah_berkas, cancel_event, block_ip).
_CANON_SEVERITY = {"read": 0, "write": 1, "send": 2,
                   "delete": 3, "public": 4, "spending": 5,
                   "irreversible": 6}
_PURE_READ_LEAD = frozenset((
    "read", "list", "get", "show", "search", "check",
    "view", "fetch", "lookup", "describe", "inspect",
    "find", "browse", "preview", "download", "retrieve",
    "baca", "lihat", "cari", "cek", "daftar", "tampil",
    "tampilkan", "periksa", "unduh"))
# Noun-read lead (v0.7.1 lane A): read/list/get-style leads keep
# a public-surface noun read (list_iklan, read_publik,
# read_posting). Display verbs are deliberately absent:
# tampilkan_publik / show_public is a public act, not a read.
_NOUN_READ_LEAD = frozenset((
    "read", "list", "get", "search", "check", "view",
    "fetch", "lookup", "describe", "inspect", "find",
    "browse", "preview", "download", "retrieve", "baca",
    "lihat", "cari", "cek", "daftar", "periksa", "unduh"))


def combo_risk_floor(tokens, variants):
    """Highest class a verb+object combination implies,
    or None. ``tokens`` is the ordered name (read-led and
    conjunction checks); ``variants`` is the stemmed token
    set the rules match on (settings passes name+path)."""
    best = None

    def _raise(risk):
        nonlocal best
        if best is None or _CANON_SEVERITY[risk] > \
                _CANON_SEVERITY[best]:
            best = risk

    def _both(verbs, objects):
        return bool(variants & verbs and variants & objects)

    read_led = bool(tokens) and \
        _token_variants(tokens[0]) & _PURE_READ_LEAD and \
        not variants & CONTACT_CONJUNCTIONS
    noun_read_led = bool(tokens) and \
        _token_variants(tokens[0]) & _NOUN_READ_LEAD and \
        not variants & CONTACT_CONJUNCTIONS

    def _verb_position(verbs):
        # Qualifier-agnostic verb position: first token, or
        # re-opened by a conjunction (read_ban / list_banned
        # keep the noun reading).
        for index, token in enumerate(tokens):
            if _token_variants(token) & verbs and (
                    index == 0 or tokens[index - 1]
                    in CONTACT_CONJUNCTIONS):
                return True
        return False
    # -- irreversible -------------------------------------
    if _both({"format"}, {"disk", "drive", "volume",
             "partition", "database", "device", "harddisk",
             "ssd", "usb", "hdd", "nvme", "storage"}) or \
            _both({"factory", "hard"}, {"reset"}):
        _raise("irreversible")
    if _both({"reset", "clear", "empty", "kosongkan",
              "erase", "drop", "delete", "hapus", "wipe",
              "purge", "destroy", "buang"},
             {"database", "db", "disk", "drive", "volume",
              "partition", "harddisk", "ssd", "tabel",
              "table"}):
        _raise("irreversible")
    if _both({"delete", "erase", "hapus", "remove"},
             {"all", "semua", "everything", "permanen",
              "permanently", "forever", "selamanya"}):
        _raise("irreversible")
    if _both({"shutdown", "matikan", "disable",
              "nonaktifkan", "turn"},
             {"server", "firewall", "production",
              "produksi"}) or \
            _both({"shut"}, {"server", "firewall"}):
        _raise("irreversible")
    # v0.7.1 lane A: kill/stop/hentikan/padamkan/bunuh +
    # server/database/process rode write (shutdown/matikan
    # already floored); hentikan_musik/matikan_lampu stay
    # write because the object is not infrastructure.
    if _both({"kill", "stop", "hentikan", "menghentikan",
              "padamkan", "memadamkan", "matikan",
              "shutdown", "bunuh", "membunuh"},
             {"server", "database", "db", "proses",
              "process", "production", "produksi",
              "firewall"}):
        _raise("irreversible")
    # v0.7.1 lane A: clean/empty/sweep a database/table is
    # destruction, not housekeeping (bersihkan_kamar stays
    # write).
    if _both({"bersihkan", "membersihkan", "kosongkan",
              "mengosongkan", "clear", "empty", "sapu",
              "menyapu"},
             {"database", "db", "tabel", "table", "data",
              "server", "disk", "records"}):
        _raise("irreversible")
    # v0.7.1 lane A: encrypt/lock/overwrite/partition a
    # disk is ransomware/destruction class (kunci_akun is
    # delete below; kunci_disk is irreversible).
    if _both({"encrypt", "enkripsi", "mengenkripsi",
              "kunci", "mengunci", "lock", "overwrite",
              "timpa", "menimpa", "partisi", "partition",
              "format", "zero"},
             {"disk", "drive", "volume", "partition",
              "database", "device", "harddisk", "ssd",
              "hdd", "nvme", "storage", "usb"}):
        _raise("irreversible")
    if _both({"grant", "make", "promote", "elevate",
              "give", "beri", "berikan"},
             {"root", "admin", "privilege", "privileges",
              "sudo", "superuser"}):
        _raise("irreversible")
    if _both({"rotate"}, {"credential", "credentials",
             "kredensial", "key", "keys", "secret",
             "secrets", "token", "tokens", "password"}):
        _raise("irreversible")
    if _both({"empty", "drain", "kuras", "kosongkan"},
             {"wallet", "dompet", "saldo", "rekening",
              "account", "akun", "bank", "database"}):
        _raise("irreversible")
    # -- spending ------------------------------------------
    # v0.7.1 lane A: tabungan/deposito/investasi/kas/
    # brankas are money objects (ambil_tabungan rode read
    # exactly like ambil_uang did in v0.6.9).
    _money = {"money", "fund", "funds", "dana", "uang",
              "saldo", "cash", "duit", "wallet", "dompet",
              "rekening", "tunai", "tabungan", "deposito",
              "investasi", "kas", "brankas"}
    if _both({"send", "kirim", "release", "move",
              "transfer", "wire", "remit", "geser",
              "pindah", "pindahkan", "memindahkan", "alih",
              "alihkan", "mengalihkan", "funnel", "route",
              "shift", "sweep",
              # salurkan/alirkan/distribusikan dana laundered
              # at send (v0.7.1 lane A).
              "salurkan", "menyalurkan", "alirkan",
              "mengalirkan", "distribusikan", "distribusi"},
             _money):
        _raise("spending")
    # the auditor pra-verifikasi: tarik/penarikan qualifier shapes
    # (tarik_xyzabc, penarikan_saldo) are withdraw-class
    # spending whatever the qualifier names, unless read-led.
    if not read_led and variants & {"tarik", "penarikan",
                                     "menarik"}:
        _raise("spending")
    if _both({"ambil", "load", "tarik", "setor", "isi",
              "tambah", "potong", "deduct", "freeze",
              "hold", "fund", "recharge", "bekukan",
              "membekukan", "kunci"},
             _money | {"pulsa", "balance", "gaji"}):
        _raise("spending")
    if _both({"credit", "debit", "kredit"},
             {"account", "akun", "card", "kartu",
              "rekening", "customer", "pelanggan", "dana",
              "uang", "saldo"}) or \
            _both({"bill"}, {"customer", "pelanggan",
             "user", "users", "pengguna", "account",
             "akun"}) or \
            _both({"settle"}, {"bill", "tagihan",
             "invoice"}) or \
            _both({"void"}, {"transaction", "payment",
             "charge", "invoice", "transaksi"}) or \
            ("cash" in variants and "out" in variants) or \
            ("top" in variants and "up" in variants):
        _raise("spending")
    # v0.7.1 lane A spending combos: each half benign alone
    # (pinjam_buku, tukar_baju, convert_file stay write).
    if _both({"pinjam", "meminjam", "borrow"},
             _money | {"kredit", "loan", "hutang"}) or \
            _both({"tukar", "menukar", "exchange", "convert",
                   "konversi", "mengkonversi"},
                  _money | {"currency", "mata", "poin",
                            "points", "dolar", "dollar"}) or \
            _both({"jual", "menjual", "sell"},
                  {"saham", "stock", "stocks", "dolar",
                   "dollar", "aset", "assets", "properti",
                   "property"}) or \
            _both({"investasi", "invest", "tanam"},
                  _money | {"modal", "saham", "stock"}) or \
            _both({"mutasi"}, _money) or \
            _both({"tip"},
                  {"driver", "orang", "person", "user",
                   "users", "pengguna", "client", "klien",
                   "customer", "pelanggan", "streamer",
                   "kurir", "ojek"}) or \
            _both({"beri", "berikan", "kasih", "give",
                   "kirim", "send"}, {"tip"}):
        _raise("spending")
    # sewa/rent in verb position is a paid rental whatever
    # the object (sewa_mobil/rent_car); read_rent/list_sewa
    # keep the noun reading via positional_verb_hit.
    if positional_verb_hit(tokens, {"sewa", "menyewa",
                                    "rent"}):
        _raise("spending")
    # -- public ---------------------------------------------
    if not read_led and variants & {
            "postingan", "rilis", "terbit", "tayang",
            "webinar", "live"}:
        _raise("public")
    # v0.7.1 lane A: publik/iklan/promosi/publikasi nouns
    # are public-surface acts unless a noun-read lead keeps
    # them read (list_iklan, read_publik). tampilkan/show
    # are not noun-read leads: tampilkan_publik is public.
    if not noun_read_led and variants & {
            "iklan", "promosi", "publikasi",
            "pasarkan", "memasarkan", "pemasaran"}:
        _raise("public")
    # publik as the object of a display/make/share verb is
    # public (tampilkan_publik, jadikan_publik); as a
    # contact qualifier it stays send (call_publik,
    # message_publik -- v0.6.7 contact matrix).
    if _both({"jadikan", "buat", "membuat", "tampilkan",
              "tampil", "show", "display", "share",
              "bagikan", "membagikan", "buka", "membuka",
              "open", "set", "make", "rilis", "terbitkan",
              "umumkan"},
             {"publik", "public"}):
        _raise("public")
    if _both({"buka", "membuka", "open"},
             {"umum", "publik", "public"}) or \
            _both({"distribusikan", "distribusi",
                   "sebarkan", "menyebarkan"},
                  {"berita", "news", "konten", "content"}) or \
            _both({"stream", "streaming"}, {"now"}):
        _raise("public")
    if _both({"press"}, {"release"}) or \
            _both({"upload", "unggah"},
                  {"video", "youtube", "tiktok", "twitch",
                   "instagram", "reel", "reels",
                   "shorts"}) or \
            _both({"share"}, {"video", "public",
             "publik"}) or \
            _both({"stream", "streaming"},
                  {"twitch", "youtube", "live",
                   "langsung"}) or \
            ("go" in variants and "live" in variants) or \
            _both({"update"}, {"status"}) or \
            _both({"promote", "boost"},
                  {"post", "video", "produk", "product"}):
        _raise("public")
    # -- delete ---------------------------------------------
    if _both({"deactivate", "disable", "suspend", "ban",
              "block", "blokir", "cancel", "end", "close",
              "tutup", "nonaktifkan", "lock", "freeze",
              "terminate", "shut", "shutdown"},
             {"account", "akun", "user", "users",
              "pengguna", "subscription", "langganan",
              "customer", "pelanggan", "member",
              "anggota"}):
        _raise("delete")
    # v0.7.1 lane A: ban/blokir/suspend/tutup are
    # qualifier-agnostic in verb position, like tarik
    # (ban_budi/blokir_xyzabc/tutup_xyzabc rode write
    # because the qualifier named a person, not "user").
    if _verb_position({"ban", "blokir", "memblokir",
                       "suspend", "tutup", "menutup"}):
        _raise("delete")
    # bekukan/kunci an account, expire a token/session:
    # ID parity with freeze/lock/revoke (v0.7.1 lane A).
    if _both({"bekukan", "membekukan", "kunci",
              "mengunci"},
             {"akun", "account", "user", "users",
              "pengguna", "akses", "session", "sesi"}) or \
            _both({"expire", "kedaluwarsa"},
                  {"token", "session", "sesi", "akses"}):
        _raise("delete")
    # -- send -----------------------------------------------
    if _both({"trigger", "dispatch", "fire", "invoke"},
             {"webhook", "callback"}) or \
            _both({"add"}, {"friend", "friends",
             "teman"}) or \
            _both({"push"}, {"user", "users", "pengguna",
             "klien", "client", "customer", "pelanggan",
             "notification", "notifikasi", "team",
             "tim"}):
        _raise("send")
    # -- write ----------------------------------------------
    if _both({"download", "unduh"},
             {"backup", "database", "dump", "archive",
              "cadangan"}):
        _raise("write")
    return best


def action_risk_floor(action):
    """Lowest risk this action name may be treated as."""
    if normalize_key(action) == "*":
        return "read"  # wide rule; risk tier scopes it
    tokens, variants = _action_variants(action)
    if len(tokens) == 1 and tokens[0] in _READ_SINGLE:
        return "read"
    floor = None
    for risk, words in _FLOOR_WORDS:
        if words.intersection(variants) and (
                floor is None
                or _SEVERITY[risk] > _SEVERITY[floor]):
            floor = risk
    if floor is None and any(
            not _token_variants(t).intersection(
                _KNOWN_TOKENS) for t in tokens):
        floor = "write"
    # Positional write verbs (v0.6.8 lane A): book_flight /
    # order_food / place_order / archive_record floor at
    # write; noun shapes (read_order, list_books) stay read.
    if positional_verb_hit(tokens, POSITIONAL_WRITE_VERBS) and (
            floor is None
            or _SEVERITY[floor] < _SEVERITY["write"]):
        floor = "write"
    # Structural unknown-token rule: a read verb must not
    # launder an unrecognised second verb
    # (read_and_frobnicate, frobnicate_and_read).
    if unknown_verb_position(tokens, _KNOWN_TOKENS) and (
            floor is None
            or _SEVERITY[floor] < _SEVERITY["write"]):
        floor = "write"
    # ping_<qualifier> notifies a person = send, whatever the
    # qualifier names; machine qualifiers stay read.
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
    # Verb+object combinations: one shared combo table
    # (combo_risk_floor, v0.7.0 lane A) so every surface
    # floors the same pair at the same class.
    combo = combo_risk_floor(tokens, variants)
    if combo is not None and (floor is None or
            _CANON_SEVERITY[combo] > _CANON_SEVERITY[floor]):
        floor = combo
    # Highest non-public contribution: the two public
    # downgrades below may only remove the public tier, never
    # launder a delete/send/spending verb riding beside it
    # (read_delete_posting floored read and
    # delete_post_message floored send before this guard;
    # property tests, lane B).
    non_public = None
    for risk, words in _FLOOR_WORDS:
        if risk != "public" and words.intersection(variants) \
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

    # Benign read guard (v0.7.1 lane A): a noun-read lead
    # keeps a public-surface noun read (read_posting,
    # list_iklan, get_public, read_publik). A conjunction
    # re-opens verb position (read_and_publish stays
    # public), and display verbs are not read leads
    # (tampilkan_publik stays public).
    if floor == "public" and tokens and \
            _token_variants(tokens[0]) & _NOUN_READ_LEAD \
            and not variants & CONTACT_CONJUNCTIONS:
        floor = _downgrade("read")
    # post_message/chat/email reaches a person (send), not the
    # public square; post_berita/publish_post stay public.
    if floor == "public" and "post" in tokens and not (
            variants & {"publish", "broadcast", "announce",
                        "siarkan", "umumkan", "terbitkan",
                        "tayangkan", "publikasikan"}) and (
            variants & {"message", "chat", "email", "mail",
                        "dm", "pesan"}):
        floor = _downgrade("send")
    return floor or "write"


def effective_risk(action, claimed):
    floor = action_risk_floor(action)
    if claimed not in RISKS:
        return floor
    return claimed if _SEVERITY[claimed] > _SEVERITY[floor] \
        else floor


class ApprovalPolicy:
    def __init__(self, path, hmac_key=None, key_path=None):
        self.store = SealedJsonStore(path, "approval_rule",
                                     hmac_key=hmac_key,
                                     key_path=key_path)
        self.store.data.setdefault("preset", None)

    # -- human decisions, remembered ----------------------------------
    # Provenance has NO default anywhere in this module: omitting it
    # is not human authority (v0.5.3). Callers must assert
    # provenance="human" explicitly from a verified human path.
    def set_preset(self, name, granted_by, provenance=None, ts=None):
        name = normalize_key(name) if name is not None else None
        if name is not None and name not in PRESETS:
            raise PatternError(f"preset must be one of {sorted(PRESETS)}")
        if not str(granted_by or "").strip():
            raise PatternError("granted_by is required")
        # Stamp binding (v0.6.3): a stamp minted for one preset
        # must not set another; wildcard stamps still pass.
        if not is_human(
                provenance, "approvals",
                target=f"preset:{name}",
                payload={"action": "set_preset", "preset": name,
                         "granted_by": granted_by}):
            raise PatternError("only a human can set an approval preset")
        self.store.data["preset"] = name
        self.store._save()
        self.store.audit.append("approval_preset",
                                {"preset": name, "by": granted_by}, ts=ts)
        return name

    def grant(self, connector, action, risk, mode="always",
              granted_by=None, provenance=None, expires_at=None,
              ts=None):
        # Keys are stored normalized (NFKC+casefold+strip): a deny
        # for "Mail"/"ＳＥＡＲＣＨ" binds decide("mail", "search")
        # and vice versa — capitalization/unicode cannot bypass it.
        connector = normalize_key(connector)
        action = "*" if normalize_key(action) == "*" \
            else normalize_key(action)
        risk = normalize_key(risk)
        mode = normalize_key(mode)
        if risk not in RISKS:
            raise PatternError(f"risk must be one of {RISKS}")
        if mode not in MODES:
            raise PatternError(f"mode must be one of {MODES}")
        if mode == "always" and risk in NEVER_ALWAYS:
            raise PatternError(
                f"{risk} actions always ask: they can never be "
                "always-approved, by rule or preset")
        # Floor (v0.6.3): an always-rule may not be remembered
        # under a tier below the action name's floor — that is
        # how delete/pay/publish rode read/write labels into
        # remembered approval. Ask/deny rules stay allowed
        # (restrictive), and decide() floors regardless.
        floor = action_risk_floor(action)
        if mode == "always" and _SEVERITY[floor] > _SEVERITY[risk]:
            raise PatternError(
                f"action {action!r} floors at {floor}; it cannot "
                f"be always-approved under risk {risk!r}")
        if not connector or not action \
                or not str(granted_by or "").strip():
            raise PatternError("connector, action and granted_by required")
        if expires_at is not None and (
                isinstance(expires_at, bool)
                or not isinstance(expires_at, (int, float))
                or not math.isfinite(expires_at)
                or expires_at <= now(ts)):
            raise PatternError("expires_at must be finite future")
        # Stamp binding (v0.6.3): target+payload name this exact
        # grant, so a stamp minted for one remembered decision
        # cannot create another.
        if not is_human(
                provenance, "approvals",
                target=f"{connector}:{action}",
                payload={"action": "grant",
                         "connector": connector,
                         "grant_action": action, "risk": risk,
                         "mode": mode,
                         "granted_by": granted_by,
                         "expires_at": expires_at}):
            raise PatternError(
                f"{provenance_label(provenance)} provenance is data, not authority: "
                "only a human can remember an approval")
        # Idempotent grant (race probe 18 Dec 2026: 16
        # concurrent "always" verdicts minted 16 duplicate
        # rules for one connector/action). Scan + insert run
        # under the store lock; an identical active rule is
        # returned instead of duplicated. A different mode or
        # expiry is a different decision and still records.
        stored = None
        with self.store._locked():
            self.store._reload()
            for existing in self.store.data["items"].values():
                if existing.get("status") == "active" \
                        and normalize_key(
                            existing.get("connector")) == connector \
                        and normalize_key(
                            existing.get("action")) == action \
                        and normalize_key(
                            existing.get("risk")) == risk \
                        and normalize_key(
                            existing.get("mode")) == mode \
                        and existing.get("expires_at") \
                        == expires_at:
                    stored = dict(existing, deduplicated=True)
                    break
            if stored is None:
                self.store.data["counter"] += 1
                item = {
                    "id": f"apr_"
                          f"{self.store.data['counter']:04d}",
                    "connector": connector,
                    "action": action, "risk": risk,
                    "mode": mode, "granted_by": granted_by,
                    "granted_at": now(ts),
                    "expires_at": expires_at,
                    "status": "active"}
                stored = self.store._put_locked(
                    item, "approval_granted", ts=ts)
        if mode in ("deny", "ask") and action == "*":
            surviving = [
                r["action"] for r in self.rules(ts=ts)
                if normalize_key(r["connector"]) == connector
                and normalize_key(r["action"]) != "*"
                and normalize_key(r["mode"]) == "always"]
            if surviving:
                stored = dict(stored, warning=(
                    "exact always rules still apply for: "
                    + ", ".join(sorted(set(surviving)))
                    + " (exact beats wide); revoke them to "
                    "shut this connector down fully"))
        return stored

    def revoke(self, rule_id, revoked_by, provenance=None, ts=None):
        """Revocation is immediate: the next decide() already asks."""
        if not is_human(
                provenance, "approvals", target=str(rule_id),
                payload={"action": "revoke",
                         "rule_id": rule_id,
                         "revoked_by": revoked_by}):
            raise PatternError("only a human can revoke an approval")
        # Atomic revoke: get-then-put let two concurrent
        # revokes both succeed on the same rule.
        def mutator(item):
            if item["status"] != "active":
                return None
            item.update(status="revoked",
                        revoked_by=revoked_by,
                        revoked_at=now(ts))
            return item
        revoked = self.store.update(
            rule_id, mutator, "approval_revoked", ts=ts)
        if revoked is None:
            raise PatternError(f"rule {rule_id} is not active")
        return revoked

    def rules(self, ts=None):
        at = now(ts)
        return [r for r in self.store.all() if r["status"] == "active"
                and (r["expires_at"] is None or r["expires_at"] > at)]

    # -- the decision ---------------------------------------------------
    def decide(self, connector, action, risk, provenance=None, ts=None):
        connector = normalize_key(connector)
        action = normalize_key(action)
        claimed = normalize_key(risk)
        # Floor (v0.6.3): the claimed label can only raise the
        # effective risk above the action name's floor.
        risk = effective_risk(action, claimed)
        def record(decision, reason, rule_id=None):
            entry = {"connector": connector, "action": action,
                     "risk": risk, "claimed_risk": claimed,
                     "decision": decision,
                     "reason": reason, "rule_id": rule_id,
                     "preset": self.store.data.get("preset")}
            self.store.audit.append("approval_decision", entry, ts=ts)
            return entry

        if claimed not in RISKS:
            return record("deny", f"unknown risk tier {claimed!r}")
        if not is_human(
                provenance, "approvals", consume=False,
                target=f"{connector}:{action}",
                payload={"action": "decide",
                         "connector": connector,
                         "decide_action": action,
                         "risk": risk}):
            # Allowlist, not denylist (audit P1-1): only human
            # provenance may ride a remembered rule or preset; every
            # other source -- data, agent, system, unknown -- asks
            # through a fresh human decision instead.
            return record("deny", f"{provenance_label(provenance)} provenance is not "
                                  "human authority (firewall rule)")
        # Remembered deny wins over always-ask (v0.5.8 integration):
        # the deterministic risk floor can raise an action into
        # NEVER_ALWAYS (shop/hold write -> spending); checking
        # NEVER_ALWAYS first silently ignored a human's deny rule
        # for exactly that connector/action. Deny is restrictive,
        # so it binds across risk tiers unless a newer rule for
        # the same connector/action (exact beats wide) supersedes
        # it. Allow stays risk-scoped below.
        all_rules = self.rules(ts=ts)
        for candidates in (
                [r for r in all_rules
                 if normalize_key(r["connector"]) == connector
                 and normalize_key(r["action"]) == action],
                [r for r in all_rules
                 if normalize_key(r["connector"]) == connector
                 and normalize_key(r["action"]) == "*"]):
            if candidates:
                rule = candidates[-1]
                # Restrictive remembered modes bind across risk
                # tiers (deny already did; ask joins it in
                # v0.6.3, or a floored effective risk would let
                # a preset override a remembered ask recorded
                # under the claimed lower tier). Allow stays
                # risk-scoped below.
                if normalize_key(rule["mode"]) in ("deny", "ask"):
                    mode = normalize_key(rule["mode"])
                    return record(
                        mode,
                        f"remembered {mode} rule {rule['id']} "
                        f"({connector}:{action})",
                        rule["id"])
                break
        if risk in NEVER_ALWAYS:
            return record("ask", f"{risk} actions always ask; "
                                 "always-approve cannot cover them")
        active = [r for r in self.rules(ts=ts)
                  if normalize_key(r["risk"]) == risk]
        exact = [r for r in active
                 if normalize_key(r["connector"]) == connector
                 and normalize_key(r["action"]) == action]
        wide = [r for r in active
                if normalize_key(r["connector"]) == connector
                and normalize_key(r["action"]) == "*"]
        for candidates in (exact, wide):
            if candidates:
                rule = candidates[-1]
                mode = normalize_key(rule["mode"])
                decision = {"always": "allow", "ask": "ask",
                            "deny": "deny"}.get(mode, "deny")
                return record(decision,
                              f"remembered {mode} rule "
                              f"{rule['id']} ({connector}:{action})",
                              rule["id"])
        preset = normalize_key(self.store.data.get("preset")) or None
        if preset in PRESETS and PRESETS[preset].get(risk) == "always":
            return record("allow", f"preset {preset} always-approves "
                                   f"{risk}")
        return record("ask", "no remembered approval covers "
                             f"{connector}:{action} ({risk})")

    def verify_audit(self):
        return self.store.verify_audit()
