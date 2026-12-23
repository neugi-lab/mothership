"""Settings, secure vault, and connectors — no terminal required.

NeuGI MotherShip — a proof-carrying mothership powered by SubQ Savant + Snap reflex.

Layperson-first (v0.5.4, hardened v0.5.5): settings are structured
cards with plain English labels, one-tap connector setup, and
human-readable errors. Nobody edits JSON/TOML; that layer exists
only as a hidden advanced view. API keys go into the vault:
encrypted at rest (HMAC-CTR keystream + encrypt-then-MAC under a
vault key, separate subkeys for encryption and MAC, the
MAC bound to the entry name and status), never displayed, never
logged, revocable, and every use is egress-audited by connector +
host + purpose (never the secret itself).

Custom connectors, Claude-style: build one from an OpenAPI
document, an MCP descriptor, or plain documentation text. The draft
is quarantined, tested by building the real request for every
operation against a mock transport (the egress host is derived
from the built URL, never trusted from the mock's own report), and
only a scoped human approval activates it. Egress is fail-closed:
a draft with no hosts cannot be tested or activated unless a human
explicitly declares ``egress_none``; private/metadata/local hosts
and plain ``http`` are refused unless a human stamp records the
override. The quarantine test result is bound by hash to the exact
operations + hosts + scopes tested; activation re-verifies it.
Scope inference has a deterministic floor from the operation
name/path (delete/send/pay/...), which untrusted hints such as
``readOnlyHint`` or a GET method can raise but never lower.

Secret use is gated: ``ConnectorCatalog.use_secret`` is the
sanctioned path (connector enabled, scope granted, host on the
connector allowlist, purpose from a closed enum bound to the
scope it needs, optional operation bound to its stored scope,
callback result must not contain the secret in raw, encoded, or
split form). Direct ``Vault.use`` is not a bypass: it checks the
same catalog state in the same home, so a connector that was
never enabled — or was revoked — cannot use its key through the
direct path either (audit v0.5.5 P0-4); anything else is refused
and audited as a deny.

Every value handed out of this module is a deep copy, and every
value handed in is copied before storage, so a caller mutating a
returned dict/list cannot mutate sealed state (audit P0-3, defence
in depth alongside the store-level fix). Human stamps are checked
with target + payload binding so a stamp minted for one setting /
connector / key cannot be replayed against another (P1-1); the
minting path must bind the payload it showed the human.
"""
import base64
import codecs
import copy
import hashlib
import hmac
import ipaddress
import json
import os
import pathlib
import re
import secrets
import socket
import stat
import threading
import time
from urllib.parse import quote, urlparse

from mothership_organism._log import HashChainLog
from mothership_trust._patterns import JsonStore, PatternError
from mothership_trust.approvals import (
    BENIGN_TOKENS_EXTRA, CONTACT_CONJUNCTIONS, CONTACT_NOUN_PREV,
    CONTACT_VERBS, POSITIONAL_WRITE_VERBS, READ_VERBS,
    SIDE_EFFECT_SEND, SIDE_EFFECT_WRITE, combo_risk_floor,
    contact_stem, ping_qualifier_send, positional_verb_hit,
    unknown_verb_position)
from mothership_trust.authority import is_human

from .gateway import verify_signature as _verify_signature


class SettingsError(ValueError):
    """A settings/vault/connector operation was refused."""


# -- structured settings -------------------------------------------------

SETTINGS_SCHEMA = {
    # Honest wiring (v0.6.9 lane B): every card carries a
    # ``wired`` label saying what changing it actually does
    # today. A saved preference with no consumer must say so
    # in the backend card too, not only in the web UI -- the
    # CLI ``settings list`` renders this help verbatim, and it
    # used to promise "Local keeps everything on this machine"
    # for a choice nothing reads.
    "language": {"label": "Language", "kind": "choice",
                 "choices": ["English", "Bahasa Indonesia"],
                 "default": "English",
                 "help": "App menu language only.",
                 "wired": "page labels only: changes nav, "
                          "Settings headings and labels, "
                          "wizard steps and chips on this page "
                          "immediately, no reload; the long "
                          "technical detail under each setting "
                          "stays in English. It does not change "
                          "reply language or where live runs "
                          "send your workspace"},
    "update_check": {"label": "Check for updates",
                     "kind": "toggle", "default": True,
                     "help": "Look for a newer MotherShip "
                             "release when the app opens "
                             "and once an hour. A down-arrow "
                             "appears beside the version "
                             "only when a newer stable "
                             "release exists. Clicking the "
                             "version checks by hand any "
                             "time, even with this off.",
                     "wired": "wired: the backend asks "
                              "GitHub for the latest stable "
                              "release metadata (no user or "
                              "machine identifier sent); "
                              "nothing downloads or installs "
                              "from a check"},
    "model_provider": {"label": "Brain (model provider)",
                       "kind": "choice",
                       "choices": ["SubQ Savant",
                                   "Kilo keyless (no key)",
                                   "Local model", "Other API"],
                       "default": "SubQ Savant",
                       "help": "Where the thinking happens. "
                               "The core brain is SubQ Savant "
                               "giant context + Snap reflex; "
                               "live core runs need your own "
                               "key. Savant takes text+image "
                               "input natively (measured "
                               "18 Dec 2026); Kilo keyless is "
                               "an explicit opt-in live brain: free "
                               "router alias, prompts leave "
                               "this machine to a third party, "
                               "may be rate-limited, served "
                               "model may vary, provider "
                               "logging/retention follows "
                               "provider terms, not private. "
                               "Default "
                               "API is SubQ; another model is "
                               "BYOK below (base URL, model, "
                               "vault key). "
                               "Offline demo/ingest/scan need "
                               "no key; Local model is a "
                               "privacy opt-in: a model server "
                               "on this machine only "
                               "(loopback, e.g. Ollama or "
                               "LM Studio), off until you turn "
                               "it on below.",
                       "wired": "wired as a safety gate in "
                                "CLI fix/assist: SubQ Savant "
                                "is the default live core "
                                "brain; Kilo keyless is wired "
                                "as an explicit opt-in live "
                                "brain (kilo-auto/free, no key) "
                                "for app chat and CLI "
                                "fix/assist when chosen; "
                                "Local model drives app chat "
                                "to a loopback OpenAI-compatible "
                                "server on this machine when "
                                "the local-model opt-in below "
                                "is on and its model is set "
                                "(CLI live runs still block: "
                                "the local brain is chat-only "
                                "today); Other API drives "
                                "chat via BYOK when its "
                                "allowlisted config is "
                                "complete, otherwise it also "
                                "blocks default live runs "
                                "instead of silently sending "
                                "your workspace to Savant, and "
                                "does NOT keep your code on "
                                "this machine today. Explicit "
                                "--live/--routing-config "
                                "overrides per run and says so"},
    "byok_base_url": {"label": "BYOK base URL (other model)",
                      "kind": "text", "default": "",
                      "help": "OpenAI-compatible base URL of "
                              "your own provider, https only. "
                              "Default API stays SubQ.",
                      "wired": "drives chat when the brain "
                               "is Other API, the host is on "
                               "the BYOK allowlist (known "
                               "OpenAI-compatible providers), "
                               "the model is set, the key is "
                               "in the vault, and the BYOK "
                               "connector has spending scope. "
                               "A typed host outside the "
                               "allowlist never receives the "
                               "key; choosing Other API with "
                               "an incomplete BYOK config "
                               "blocks Savant instead of "
                               "silently using it"},
    "byok_model": {"label": "BYOK model (other model)",
                   "kind": "text", "default": "",
                   "help": "Model name at your BYOK provider. "
                           "The API key itself goes in the "
                           "vault as byok_api_key, never here.",
                   "wired": "the model sent to your BYOK "
                            "provider when Other API drives "
                            "chat, see BYOK base URL"},
    # Local model (BYOK-local lane): born disabled. The brain
    # choice alone never contacts a local server; this opt-in
    # plus a loopback-only base URL plus a model name are all
    # required before chat may drive a model on this machine.
    # No key is required; an optional key lives in the vault
    # as local_model_api_key behind the local_model connector.
    "local_model_enabled": {
        "label": "Local model on this machine (opt-in)",
        "kind": "toggle", "default": False,
        "help": "Off by default. On lets chat use a model "
                "server running on this computer only "
                "(Ollama, LM Studio, or similar) when the "
                "brain above is Local model. Nothing is "
                "contacted while this is off.",
        "wired": "drives app chat when the brain is Local "
                 "model, this opt-in is on, the loopback "
                 "base URL below is valid, and a model name "
                 "is set; otherwise Local model blocks "
                 "Savant instead of silently using it"},
    "local_model_base_url": {
        "label": "Local model address (loopback only)",
        "kind": "text",
        "default": "http://127.0.0.1:11434/v1",
        "help": "OpenAI-compatible address of your local "
                "model server on this machine only: "
                "127.0.0.1, localhost, or ::1. The default "
                "is Ollama; LM Studio is usually "
                "http://127.0.0.1:1234/v1. Any other host "
                "is refused, so this can never become a "
                "back door to the network.",
        "wired": "the loopback endpoint chat calls when "
                 "Local model drives chat; validated "
                 "loopback-only at save time and again at "
                 "call time, redirects refused, proxy "
                 "environment ignored"},
    "local_model_model": {
        "label": "Local model name",
        "kind": "text", "default": "",
        "help": "Model name your local server serves, "
                "exactly as it lists it (for example "
                "llama3.1 or qwen2.5-coder). No key is "
                "required; if your server wants one, it "
                "goes in the vault as local_model_api_key, "
                "never here.",
        "wired": "the model sent to your local server when "
                 "Local model drives chat, see Local model "
                 "address"},
    "approval_mode": {"label": "Approvals", "kind": "choice",
                      "choices": ["Ask me every time",
                                  "Ask for risky things",
                                  "Read-only without asking"],
                      "default": "Ask for risky things",
                      "help": "Sending, deleting, spending, and "
                              "publishing always ask, whatever "
                              "you pick here.",
                      "wired": "wired in CLI fix: Ask me "
                               "every time asks about each "
                               "edit, Ask for risky things "
                               "asks once for the exact diff "
                               "plus tests, Read-only without "
                               "asking stops before applying "
                               "edits. Explicit --approve "
                               "overrides for one run. "
                               "Sending, deleting, spending "
                               "and publishing always ask"},
    "channels_enabled": {"label": "Chat channels", "kind": "multi",
                         "choices": ["Telegram", "WhatsApp",
                                     "Slack"],
                         "default": [],
                         "help": "Where you can talk to "
                                 "MotherShip. All three are "
                                 "real and start OFF; each "
                                 "also needs its allowlist "
                                 "and secrets below before "
                                 "anything connects.",
                         "wired": "all three wired, born OFF: "
                                  "Telegram long-polls "
                                  "(getUpdates) only while a "
                                  "bot token is in the vault "
                                  "(telegram connector, send "
                                  "scope) or the "
                                  "MOTHERSHIP_TELEGRAM_BOT_TOKEN "
                                  "environment variable and "
                                  "the Telegram chat allowlist "
                                  "names a chat id. Slack and "
                                  "WhatsApp are webhook "
                                  "channels: signed webhooks "
                                  "are accepted only while "
                                  "ticked here, the allowlist "
                                  "names a peer, and the "
                                  "signing secret plus token "
                                  "are in the vault (slack / "
                                  "whatsapp connector, send "
                                  "scope) or the environment; "
                                  "your own public HTTPS "
                                  "tunnel or reverse proxy "
                                  "must point at the webhook "
                                  "path in docs/CHANNELS.md "
                                  "(the app binds loopback "
                                  "only). Messages from "
                                  "anyone not allowlisted are "
                                  "refused with no reply, "
                                  "replies are text only, and "
                                  "risky actions still need "
                                  "an approval card in this "
                                  "app"},
    "telegram_chat_allowlist": {
        "label": "Telegram chat allowlist", "kind": "text",
        "default": "",
        "help": "Numeric Telegram chat ids allowed to talk "
                "to MotherShip, comma separated (for example "
                "123456789). Empty means nobody: Telegram "
                "stays off even when ticked above.",
        "wired": "wired: the Telegram channel refuses "
                 "every message whose chat id is not in "
                 "this list, with no reply; the bot token "
                 "itself never goes here (vault or "
                 "environment only)"},
    "slack_allowlist": {
        "label": "Slack allowlist", "kind": "text",
        "default": "",
        "help": "Slack user ids allowed to talk to "
                "MotherShip, comma separated (for example "
                "U0123ABC456). Channel ids (C..., D...) in "
                "the same list only narrow where those "
                "users may talk; a channel id alone lets "
                "nobody in. Empty means nobody.",
        "wired": "wired: the Slack channel refuses every "
                 "signed event whose user id is not in "
                 "this list (and, when channel ids are "
                 "listed, whose channel is not one of "
                 "them), with no reply; the bot token and "
                 "signing secret never go here (vault or "
                 "environment only)"},
    "whatsapp_allowlist": {
        "label": "WhatsApp allowlist", "kind": "text",
        "default": "",
        "help": "WhatsApp numbers allowed to talk to "
                "MotherShip, comma separated, with country "
                "code (for example +6281234567890). Empty "
                "means nobody: WhatsApp stays off even "
                "when ticked above.",
        "wired": "wired: the WhatsApp channel refuses "
                 "every signed message whose sender number "
                 "is not in this list, with no reply; the "
                 "access token, app secret and verify "
                 "token never go here (vault or "
                 "environment only)"},
    "whatsapp_phone_number_id": {
        "label": "WhatsApp phone number id", "kind": "text",
        "default": "",
        "help": "The numeric phone number id from your "
                "Meta WhatsApp app (not the phone number "
                "itself). Replies are sent from it. Empty "
                "means WhatsApp cannot answer.",
        "wired": "wired: WhatsApp replies post to "
                 "graph.facebook.com under this id; it is "
                 "an identifier, not a secret, and the "
                 "access token itself stays in the vault "
                 "or environment"},
    # Fake-IP TUN consent (fix-all lane A): born empty =
    # fail closed. Per-host allowlist only, never a global
    # toggle: naming a host here is the user's explicit
    # consent for that exact https hostname to resolve into
    # 198.18.0.0/15 (fake-IP TUN range). Registered with the
    # one transport owner (mothership_http_transport) at app
    # startup and on every save, so chat/discuss/fix/Frigate/
    # BYOK/Telegram/webhook/MCP-OAuth/update legs all consult
    # the same list; every other host stays refused.
    "fake_ip_hosts": {
        "label": "Fake-IP hosts (TUN proxy consent)",
        "kind": "text", "default": "",
        "help": "Only if your network uses a fake-IP TUN "
                "proxy (public names resolve to 198.18.x.x) "
                "and live chat/fix is refused for that "
                "reason: name the exact provider hostnames "
                "you consent to, comma separated (for "
                "example api.subq.ai). Empty (the default) "
                "means no consent and those answers stay "
                "refused. Warning: consent is per host, "
                "https only; the TUN operator sees "
                "connection metadata for consented hosts, "
                "and without a real TUN a hostile DNS "
                "answer in that range would be connected "
                "to as-is (TLS certificate verification "
                "for the named host must still pass, so "
                "your key can only reach a server proving "
                "it is that host). Private, loopback and "
                "metadata answers stay refused even for "
                "consented hosts.",
        "wired": "wired: registered with the one HTTP "
                 "transport owner at startup and on save; "
                 "every credential leg (chat, discuss, "
                 "fix, Frigate, BYOK, Telegram, Slack/"
                 "WhatsApp replies, MCP OAuth, connector "
                 "runtime, MCP HTTP, update check, "
                 "downloads) accepts a 198.18.0.0/15 "
                 "answer only for a hostname named here, "
                 "https only; CLI fix/assist also read "
                 "this setting and accept one-run "
                 "--allow-fake-ip-host HOST flags. Browser "
                 "pinned mode keeps its own labelled "
                 "opt-in and does not read this list"},
    "web_search": {"label": "Web search", "kind": "toggle",
                   "default": True,
                   "help": "Built-in keyless web search and "
                           "deep research over public APIs. "
                           "No account, no key, no cost. "
                           "Pages are read as untrusted data "
                           "and cited, never obeyed.",
                   "wired": "wired: gates the built-in keyless "
                            "research command; off means no "
                            "web egress for research"},
    "voice_replies": {"label": "Voice replies", "kind": "toggle",
                      "default": False,
                      "help": "Speak chat replies aloud.",
                      "wired": "wired keyless, SWARAI "
                               "Duplex Nano System: browser/OS "
                               "speechSynthesis is the public "
                               "path today (the local SWARAI "
                               "Nano TTS voice pack is not "
                               "distributed with MotherShip "
                               "and has no download command; "
                               "chunked local TTS with "
                               "barge-in only on a machine "
                               "where that pack was installed "
                               "by hand); only while "
                               "experimental voice control "
                               "is ON. Models are not in the "
                               "repo and never download "
                               "silently"},
    "voice_speaker": {
        "label": "Voice speaker", "kind": "choice",
        "choices": ["Synthetic voice 1 (female)",
                    "Synthetic voice 2 (female)",
                    "Synthetic voice 3 (female)",
                    "Synthetic voice 4 (male)",
                    "Synthetic voice 5 (male)",
                    "Synthetic voice 6 (male)"],
        "default": "Synthetic voice 1 (female)",
        "help": "Which synthetic SWARAI Nano voice speaks "
                "voice replies. Anonymous synthetic "
                "voices; only used while experimental "
                "voice control and voice replies are ON "
                "and the local SWARAI Nano TTS is "
                "present (browser speechSynthesis "
                "fallback uses the browser/OS voice).",
        "wired": "wired keyless, local-pack only: sent as "
                 "the speaker to local SWARAI Nano TTS "
                 "only where that TTS pack was installed "
                 "by hand (it is not distributed with "
                 "MotherShip and has no download command); "
                 "no effect on the browser/OS fallback "
                 "voice, which is the public path today"},
    # Generative media seam (owner 14 Dec 2026): optional
    # BYO-key connector plug only. Default OFF, never a
    # requirement for core/input multimodal, not live until
    # the user connects their own key and approves the
    "media_generation": {
        "label": "Media generation (optional seam)",
        "kind": "toggle", "default": False,
        "help": "Placeholder seam for image / speech (TTS) / "
                "video generation: no generation provider "
                "is connected yet, so there is no Enable "
                "and no key is asked for or stored. Default "
                "off. Not required for core or input "
                "multimodal (text/image/audio/video-frame/"
                "file input). If a real provider is ever "
                "connected, generation would be spending "
                "scope, sending generated media send scope, "
                "and publishing it public scope, each "
                "asking approval for its own scope.",
        "wired": "opt-in gate only, generation not wired "
                 "yet: this toggle alone enables no "
                 "generation and makes no call; the "
                 "media_generation connector is a "
                 "placeholder seam (no Enable, no key "
                 "asked for or stored) until a real "
                 "provider is connected, and each "
                 "generation would still need approval "
                 "(spending scope)"},
    # Experimental surfaces (owner rule): born OFF, opt-in is
    # recorded here, warning shown in UI/docs. Recording the
    # opt-in never fabricates a provider: the app reports
    # effective state separately (provider present or not).
    "experimental_computer_use": {
        "label": "Experimental: computer use", "kind": "toggle",
        "default": False,
        "help": "Let the agent act with mouse/keyboard on "
                "the desktop outside the browser. Warning: "
                "experimental, not for production; every "
                "action needs its own exact-call approval "
                "and the kill switch stops it immediately. "
                "Browser actions stay in browser control; "
                "screen capture is not included.",
        "wired": "wired behind exact-call approval: a real "
                 "desktop backend is detected on this "
                 "machine (xdotool on Linux/X11, ydotool "
                 "subset on Linux/Wayland, cliclick on "
                 "macOS; no Windows desktop backend in "
                 "this build) or effective state stays OFF "
                 "with the reason shown; PARTIAL, unproven "
                 "on a physical desktop"},
    "experimental_voice_control": {
        "label": "Experimental: voice control", "kind": "toggle",
        "default": False,
        "help": "Speak to the agent and hear replies. "
                "Warning: experimental, default OFF; "
                "SWARAI Duplex Nano System, tap-to-talk "
                "half-duplex today. Listening is SWARAI "
                "ASR Nano (based on Whisper tiny by "
                "OpenAI, MIT; ggml via whisper.cpp, MIT; "
                "NeuGI did not train the ASR weights), "
                "downloaded only by the explicit command "
                "python -m mothership_app.voice_keyless "
                "download-swarai-asr-nano. Spoken replies "
                "use the "
                "browser/OS speech fallback today: the "
                "local SWARAI Nano TTS voice pack is not "
                "distributed with MotherShip and has no "
                "download command, so local TTS speaks "
                "only where that pack was installed by "
                "hand. Indonesian accuracy limited, "
                "transcript context-checked by Savant "
                "before any command, nothing auto-sent; "
                "browser speech fallback may send audio "
                "to the browser vendor.",
        "wired": "wired keyless: energy-VAD gated SWARAI "
                 "ASR Nano listening, barge-in/cancel, "
                 "lazy load + idle unload; replies spoken "
                 "by browser/OS speechSynthesis (public "
                 "path today; chunked local SWARAI Nano "
                 "TTS only where that pack was installed "
                 "by hand, it is not distributed and has "
                 "no download command). Models are not "
                 "in the repo and never download silently; "
                 "the only download is the explicit ASR "
                 "install: python -m "
                 "mothership_app.voice_keyless "
                 "download-swarai-asr-nano"},
    "experimental_screen_watch": {
        "label": "Experimental: screen watch", "kind": "toggle",
        "default": False,
        "help": "Agent observes changed screen frames. "
                "Warning: experimental; screen content is "
                "sensitive, secrets are redacted before "
                "model access.",
        "wired": "opt-in recorded; no screen-capture "
                 "provider is bundled, so effective state "
                 "stays OFF with the reason shown"},
    "experimental_browser_control": {
        "label": "Experimental: browser control",
        "kind": "toggle", "default": False,
        "help": "Agent drives a browser via DevTools (CDP). "
                "Warning: experimental; navigation/click/type "
                "still need approval per category.",
        "wired": "wired: with this ON, starting the "
                 "browser drawer launches a local Chromium "
                 "headless over loopback CDP when no "
                 "NEUGI_BROWSER_CDP_URL is configured, or "
                 "attaches to that loopback CDP endpoint "
                 "when it is; navigate/click/type/screenshot "
                 "and human takeover run on that one "
                 "session, external actions ask approval. "
                 "OFF means no browser tools are offered "
                 "in chat and the drawer does not start"},
    "experimental_memory_provenance": {
        "label": "Experimental: memory provenance",
        "kind": "toggle", "default": False,
        "help": "Warning: experimental, default OFF. New "
                "memories record source, version, validity "
                "and relation at write time so recall can "
                "explain where a fact came from. Off means "
                "nothing extra is stored.",
        "wired": "wired: gates provenance columns on the "
                 "existing MemoryFTS table and the memory "
                 "explain route"},
    "experimental_plan_annotation": {
        "label": "Experimental: plan annotation",
        "kind": "toggle", "default": False,
        "help": "Warning: experimental, default OFF. "
                "Approval cards that carry a plan freeze "
                "its lines and hash so you can comment per "
                "line before approving. Off means plans "
                "are not stored on cards.",
        "wired": "wired: gates plan freeze + per-line "
                 "annotation on the existing approval-card "
                 "record"},
    "experimental_code_graph": {
        "label": "Experimental: local code graph",
        "kind": "toggle", "default": False,
        "help": "Warning: experimental, default OFF. A local "
                "symbol/call/dependency graph of the folder in "
                "the code graph root setting answers explore "
                "queries with file:line citations before any "
                "whole-codebase read. Off means the explore "
                "tool is not offered at all.",
        "wired": "wired: gates the mothership_code_explore "
                 "tool on the built-in evidence MCP server; "
                 "stdlib census/index/sync in the existing "
                 "repo-map owner, hash staleness check, no "
                 "network and no embeddings"},
    "code_graph_root": {
        "label": "Code graph root folder", "kind": "text",
        "default": "",
        "help": "Folder the experimental local code graph "
                "indexes (absolute path on this machine). "
                "Empty means no graph and the explore tool "
                "stays unconfigured even when the toggle is on.",
        "wired": "wired: read by the MCP registry when it "
                 "builds the evidence server; never sent "
                 "anywhere"},
    "experimental_searxng_local": {
        "label": "Experimental: private local search (SearXNG / RustXNG)",
        "kind": "toggle", "default": False,
        "help": "Warning: experimental, default OFF. Search "
                "through your own SearXNG or RustXNG instance on this "
                "machine (loopback only). MotherShip bundles "
                "no search server; your instance does its own "
                "upstream fetching. Off means no local search "
                "tool is offered and nothing is queried.",
        "wired": "wired: gates the mothership_local_search "
                 "tool on the built-in evidence MCP server; "
                 "loopback-validated address, bounded JSON "
                 "fetch, results untrusted"},
    "searxng_local_url": {
        "label": "Local SearXNG / RustXNG address (loopback only)",
        "kind": "text", "default": "",
        "help": "Address of your own SearXNG or RustXNG (separate AGPL process you run yourself, standard profile) on this machine, "
                "for example http://127.0.0.1:8080. Loopback "
                "only; enable the json format in its "
                "settings.yml. Empty means unconfigured.",
        "wired": "wired: validated loopback-only on save and "
                 "again at query time; read by the MCP "
                 "registry when it builds the evidence server"},
    "proactive_daemon": {
        "label": "Proactive daemon", "kind": "toggle",
        "default": False,
        "help": "Born OFF: opt in to background ticks "
                "(heartbeat deltas, cron, goal signals, "
                "digest due-ness). Local only, delta-only, "
                "anti-spam budgets apply; it sends nothing "
                "anywhere by itself. The organism kill switch "
                "(evolve kill) stops ticks immediately.",
        "wired": "wired: the app server ticks the "
                 "ProactiveEngine on a timer while this is "
                 "on; status and last tick show in the app"},
}


def validate_loopback_url(value):
    """Parse a local-model base URL; loopback hosts only.

    The one owner for the local-model egress shape (settings
    save + byok_drive call time). Accepts http/https to
    ``localhost``, a canonical loopback IPv4 (127.0.0.0/8),
    or ``::1``, with an optional port and path prefix. Every
    other host is refused: public hosts, LAN/private
    addresses, 0.0.0.0, and encoded loopback forms
    (2130706433, 0x7f000001, 127.1) that resolvers would
    still treat as loopback but a human approving the text
    would not recognise. Credentials, query, and fragment
    are refused. Returns {scheme, host, port, path} with
    host normalised (IPv6 without brackets)."""
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(
            "Local model address must look like "
            "http://127.0.0.1:11434/v1")
    parsed = urlparse(value.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host \
            or parsed.username or parsed.password \
            or parsed.query or parsed.fragment:
        raise SettingsError(
            "Local model address must be "
            "http://127.0.0.1:PORT/v1 (or localhost / ::1) "
            "with no credentials, query, or fragment")
    try:
        port = parsed.port
    except ValueError:
        raise SettingsError(
            "Local model address port is invalid") from None
    if port is not None and not 1 <= port <= 65535:
        raise SettingsError(
            "Local model address port is invalid")
    if host != "localhost":
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            raise SettingsError(
                f"Local model host {host!r} is not on this "
                "machine: only 127.0.0.1, localhost, or ::1 "
                "are allowed, so a local model can never "
                "become a network back door") from None
        # Canonical text only: ip_address accepts 127.000.0.1
        # style spellings a human would misread; the parsed
        # form must round-trip exactly.
        if not ip.is_loopback or str(ip) != host:
            raise SettingsError(
                f"Local model host {host!r} is not a "
                "loopback address on this machine: only "
                "127.0.0.1, localhost, or ::1 are allowed")
    path = parsed.path.rstrip("/")
    if ".." in path.split("/") or "//" in path \
            or len(path) > 200:
        raise SettingsError(
            "Local model address path is malformed")
    return {"scheme": parsed.scheme, "host": host,
            "port": port or (443 if parsed.scheme == "https"
                             else 80),
            "path": path}


class SettingsStore:
    """Structured settings on a sealed store; human-stamp writes."""

    def __init__(self, home):
        home = pathlib.Path(home)
        home.mkdir(parents=True, exist_ok=True)
        self.store = JsonStore(home / "settings.json", "settings")

    def get(self, key):
        if key not in SETTINGS_SCHEMA:
            raise SettingsError(f"unknown setting {key!r}")
        item = self._item(key)
        value = item["value"] if item else \
            SETTINGS_SCHEMA[key]["default"]
        return copy.deepcopy(value)

    def set(self, key, value, provenance=None):
        raw_value = copy.deepcopy(value)
        if key not in SETTINGS_SCHEMA:
            raise SettingsError(f"unknown setting {key!r}")
        # All three chat channels are wired and born OFF
        # (Telegram polling, Slack/WhatsApp signed webhooks);
        # ticking one saves the preference, and the channel
        # stays idle until its allowlist and secrets exist.
        spec = SETTINGS_SCHEMA[key]
        if key == "fake_ip_hosts" and isinstance(value, list):
            # CLI `settings set` splits comma values into a
            # list; the stored shape is the comma string.
            value = ",".join(str(v) for v in value)
        if spec["kind"] == "choice" and value not in spec["choices"]:
            raise SettingsError(
                f"{spec['label']}: pick one of {spec['choices']}")
        if spec["kind"] == "text":
            if not isinstance(value, str) or len(value) > (
                    600 if key == "fake_ip_hosts" else 300):
                raise SettingsError(
                    f"{spec['label']}: short text only")
            value = value.strip()
            if any(m in value for m in ("sk-", "Bearer ",
                                        "api_key=", "password")):
                raise SettingsError(
                    f"{spec['label']}: secrets belong in the "
                    "vault, never in a setting")
            if key == "byok_base_url" and value:
                from urllib.parse import urlparse
                parsed = urlparse(value)
                if parsed.scheme != "https" \
                        or not parsed.hostname \
                        or parsed.username or parsed.password \
                        or parsed.query or parsed.fragment:
                    raise SettingsError(
                        "BYOK base URL must be https://host"
                        "[/path] with no credentials or query")
            if key == "byok_model" and value and any(
                    c.isspace() for c in value):
                raise SettingsError(
                    "BYOK model name must have no spaces")
            if key == "telegram_chat_allowlist":
                ids = [part.strip() for part in
                       value.split(",") if part.strip()]
                if len(ids) > 20 or any(
                        not re.fullmatch(r"-?\d{1,20}", i)
                        for i in ids):
                    raise SettingsError(
                        "Telegram chat allowlist: numeric "
                        "chat ids only, comma separated, "
                        "at most 20 (empty means nobody)")
                value = ",".join(dict.fromkeys(ids))
            if key == "slack_allowlist":
                ids = [part.strip().upper() for part in
                       value.split(",") if part.strip()]
                if len(ids) > 20 or any(
                        not re.fullmatch(
                            r"[UWCDG][A-Z0-9]{2,20}", i)
                        for i in ids):
                    raise SettingsError(
                        "Slack allowlist: Slack user ids "
                        "(U...) and optional channel ids "
                        "(C..., D...), comma separated, "
                        "at most 20 (empty means nobody)")
                value = ",".join(dict.fromkeys(ids))
            if key == "whatsapp_allowlist":
                numbers = []
                for part in value.split(","):
                    digits = re.sub(r"[\s\-()]", "",
                                    part.strip())
                    if digits.startswith("+"):
                        digits = digits[1:]
                    if digits:
                        numbers.append(digits)
                if len(numbers) > 20 or any(
                        not re.fullmatch(r"[0-9]{7,15}", n)
                        for n in numbers):
                    raise SettingsError(
                        "WhatsApp allowlist: phone numbers "
                        "with country code, comma "
                        "separated, at most 20 (empty "
                        "means nobody)")
                value = ",".join(dict.fromkeys(numbers))
            if key == "whatsapp_phone_number_id" and value:
                if not re.fullmatch(r"[0-9]{5,20}", value):
                    raise SettingsError(
                        "WhatsApp phone number id: digits "
                        "only, from your Meta WhatsApp app "
                        "(empty means WhatsApp cannot "
                        "answer)")
            if key == "local_model_base_url" and value:
                validate_loopback_url(value)
            if key == "searxng_local_url" and value:
                validate_loopback_url(value)
            if key == "code_graph_root" and value and (
                    "\x00" in value or len(value) > 300):
                raise SettingsError(
                    "Code graph root must be a plain folder path")
            if key == "local_model_model" and value and any(
                    c.isspace() for c in value):
                raise SettingsError(
                    "Local model name must have no spaces")
            if key == "fake_ip_hosts":
                # One validator, owned by the transport: exact
                # public hostnames only, no wildcards/IPs/local
                # names, at most 20. Stored normalised (lower-
                # case, deduped, sorted) so the consent the
                # human approved is the consent in force.
                from mothership_http_transport import (
                    normalise_fake_ip_hosts)
                try:
                    hosts = normalise_fake_ip_hosts(value)
                except ValueError as exc:
                    raise SettingsError(str(exc)) from None
                value = ",".join(sorted(hosts))
        if spec["kind"] == "toggle" and not isinstance(value, bool):
            raise SettingsError(f"{spec['label']}: on or off only")
        if spec["kind"] == "multi":
            if (not isinstance(value, list)
                    or any(v not in spec["choices"] for v in value)):
                raise SettingsError(
                    f"{spec['label']}: pick from {spec['choices']}")
            value = list(dict.fromkeys(value))  # dedupe, keep order
        value = copy.deepcopy(value)
        # Normalization above (strip, allowlist dedupe, multi
        # dedupe) can change the value the human stamp was
        # minted over at the app layer, which stamps the raw
        # input it received. Accept a stamp bound to either
        # the raw or the normalized form of this same input;
        # a stamp for any other value still refuses.
        if not (is_human(provenance, "settings", target=key,
                         payload={"key": key, "value": value})
                or is_human(provenance, "settings", target=key,
                            payload={"key": key,
                                     "value": raw_value})):
            raise SettingsError(
                "changing settings needs your approval tap")
        item = {"id": f"setting:{key}", "status": "active",
                "key": key, "value": value}
        self.store.put(copy.deepcopy(item), "setting_changed")
        return copy.deepcopy(value)

    def _item(self, key):
        try:
            return copy.deepcopy(self.store.get(f"setting:{key}"))
        except PatternError:
            return None

    def cards(self):
        """Plain-language setting cards for UI/CLI rendering."""
        return [{"key": key, "label": spec["label"],
                 "help": spec["help"], "kind": spec["kind"],
                 "wired": spec.get("wired", ""),
                 "choices": copy.deepcopy(spec.get("choices")),
                 "value": self.get(key)}
                for key, spec in SETTINGS_SCHEMA.items()]


# -- secure vault ----------------------------------------------------------

# Closed purpose vocabulary for secret use (P1-2): the caller may
# not invent a purpose label.
VAULT_PURPOSES = frozenset({
    "search", "read", "write", "send", "email", "calendar",
    "api", "health", "connector",
})
# Purpose is bound to the scope it needs (audit P0-4): purpose
# "send" riding a claimed/granted "read" scope is refused.
# Generic purposes (email/api/...) are read-tier on their own;
# a send/write operation must say so via purpose or operation.
_PURPOSE_MIN_SCOPE = {
    "search": "read", "read": "read", "health": "read",
    "email": "read", "calendar": "read", "api": "read",
    "connector": "read", "write": "write", "send": "send",
}
# v0.7.1 lane A: settings carries the irreversible tier
# itself, parallel to every other floor. The old split
# ceiling (wipe-class at spending, brick/delete_database at
# delete) was divergence, not tier design (the owner internal-ref).
# Irreversible (like public) is never a grantable connector
# scope: grant paths filter it out, so an irreversible
# operation is fail-closed at runtime.
_SCOPE_RANK_EARLY = {"read": 0, "write": 1, "send": 2,
                     "delete": 3, "public": 4, "spending": 5,
                     "irreversible": 6}
_NEVER_GRANTABLE = ("public", "irreversible")


def _purpose_scope_ok(purpose, scope):
    return purpose in _PURPOSE_MIN_SCOPE \
        and scope in _SCOPE_RANK_EARLY \
        and _SCOPE_RANK_EARLY[scope] >= _SCOPE_RANK_EARLY[
            _PURPOSE_MIN_SCOPE[purpose]]


def _result_strings(result, _seen=None, _depth=0):
    """Every string leaf of a callback result, in order."""
    if _depth > 32:
        return []
    if isinstance(result, str):
        return [result]
    if isinstance(result, (bytes, bytearray)):
        return [bytes(result).decode("utf-8", "ignore")]
    if isinstance(result, dict):
        _seen = _seen if _seen is not None else set()
        if id(result) in _seen:
            return []
        _seen.add(id(result))
        out = []
        for key, value in result.items():
            out.extend(_result_strings(key, _seen, _depth + 1))
            out.extend(_result_strings(value, _seen, _depth + 1))
        return out
    if isinstance(result, (list, tuple, set, frozenset)):
        _seen = _seen if _seen is not None else set()
        if id(result) in _seen:
            return []
        _seen.add(id(result))
        out = []
        for value in result:
            out.extend(_result_strings(value, _seen, _depth + 1))
        return out
    return []


def _result_values(result, _seen=None, _depth=0):
    """String *values* only (no dict keys), in order.

    Audit v0.6.0 P1-6: a provider echoing the secret split as
    ``{"a": secret[:8], "b": secret[8:]}`` slipped past the
    leaves join because the keys "a"/"b" interleaved between the
    chunks. Joining values alone reassembles the split.
    """
    if _depth > 32:
        return []
    if isinstance(result, str):
        return [result]
    if isinstance(result, (bytes, bytearray)):
        return [bytes(result).decode("utf-8", "ignore")]
    if isinstance(result, dict):
        _seen = _seen if _seen is not None else set()
        if id(result) in _seen:
            return []
        _seen.add(id(result))
        out = []
        for value in result.values():
            out.extend(_result_values(value, _seen, _depth + 1))
        return out
    if isinstance(result, (list, tuple, set, frozenset)):
        _seen = _seen if _seen is not None else set()
        if id(result) in _seen:
            return []
        _seen.add(id(result))
        out = []
        for value in result:
            out.extend(_result_values(value, _seen, _depth + 1))
        return out
    return []


def _int_values(result, _seen=None, _depth=0):
    """Integer leaves (dict values only), in order: a provider
    echoing the secret as a list of byte/codepoint numbers
    carries no string leaf at all (v0.6.3)."""
    if _depth > 32 or isinstance(result, bool):
        return []
    if isinstance(result, int):
        return [result]
    if isinstance(result, float) and result.is_integer() \
            and abs(result) < 0x110000:
        return [int(result)]
    if isinstance(result, str) and re.fullmatch(
            r"\d{1,7}", result.strip()):
        return [int(result)]
    if isinstance(result, dict):
        _seen = _seen if _seen is not None else set()
        if id(result) in _seen:
            return []
        _seen.add(id(result))
        out = []
        for value in result.values():
            out.extend(_int_values(value, _seen, _depth + 1))
        return out
    if isinstance(result, (list, tuple, set, frozenset)):
        _seen = _seen if _seen is not None else set()
        if id(result) in _seen:
            return []
        _seen.add(id(result))
        out = []
        for value in result:
            out.extend(_int_values(value, _seen, _depth + 1))
        return out
    return []


# Lookalikes NFKC does not fold: Cyrillic, Greek, Armenian and
# a few Latin-extended shapes that render as ASCII letters.
_CONFUSABLES = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c",
    "х": "x", "у": "y", "і": "i", "ј": "j", "ѕ": "s",
    "һ": "h", "ԁ": "d", "ԝ": "w", "ԛ": "q",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M",
    "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T",
    "Х": "X", "І": "I", "Ј": "J", "Ѕ": "S", "З": "3",
    "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v",
    "ο": "o", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
    "ω": "w", "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z",
    "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N",
    "Ο": "O", "Ρ": "P", "Τ": "T", "Χ": "X",
    "օ": "o", "ո": "n", "ս": "u", "ց": "g",
    "ı": "i", "ℓ": "l",
    # Ambiguous glyphs fold to one canonical form on BOTH
    # sides of the comparison: omicron-as-zero and
    # ell/eye-as-one are the same echo.
    "0": "o", "1": "l", "I": "l",
}
_CONFUSABLE_TABLE = {ord(k): v for k, v in _CONFUSABLES.items()}


def _fold_confusables(text):
    """NFKC + homoglyph fold + accent strip, for echo checks."""
    import unicodedata as _unicodedata
    folded = _unicodedata.normalize("NFKC", text)
    folded = folded.translate(_CONFUSABLE_TABLE)
    decomposed = _unicodedata.normalize("NFKD", folded)
    return "".join(
        c for c in decomposed
        if not _unicodedata.combining(c))


# Bounded DNS seam (v0.6.4): getaddrinfo has no stdlib timeout,
# so a hostile/slow resolver held OAuth and connector calls past
# their total deadline. Resolution runs on a daemon thread the
# caller waits on only until its deadline; a global cap keeps a
# stuck resolver from accumulating unbounded threads (excess
# resolutions fail closed). The abandoned thread may still
# finish in the background -- it holds no state and its answer
# is discarded. The Python HTTP legs no longer re-resolve
# internally: mothership_http_transport resolves once,
# validates every answer, and connects to a validated
# address (its own bounded seam, same pattern). Browser
# page-egress is resolve-and-block in deny_list mode and
# DNS-pinned via the loopback CONNECT proxy in pinned mode
# (mothership_http_transport.ConnectProxy).
_DNS_SLOTS = threading.BoundedSemaphore(16)


def _resolve_bounded(host, port, timeout):
    """socket.getaddrinfo(host, port, TCP) bounded by timeout.

    Raises TimeoutError past the deadline, OSError when the
    resolver fails or every resolution slot is stuck."""
    if timeout is None or timeout <= 0:
        raise TimeoutError("dns resolution deadline exceeded")
    if not _DNS_SLOTS.acquire(blocking=False):
        raise OSError("too many stuck dns resolutions; refused")
    outcome = {}

    def run():
        try:
            outcome["infos"] = socket.getaddrinfo(
                host, port, proto=socket.IPPROTO_TCP)
        except BaseException as exc:  # re-raised on caller thread
            outcome["error"] = exc
        finally:
            _DNS_SLOTS.release()

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise TimeoutError("dns resolution deadline exceeded")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("infos") or []


def _secret_in_result(secret, result, _depth=0):
    """True if the secret leaks through a callback result in raw,
    reversed, encoded (base64/32/16, hex, url-quoted, rot13), or
    split form (list of characters, chunked strings, separators
    inserted). Audit P0-4: `secret in repr(result)` alone let
    base64 and per-character lists through whole.

    v0.6.3 separator encodings: the encoded forms themselves
    arrived separator-wrapped (PEM-style line-wrapped base64,
    colon/space hex, dashed base32/reversed/rot13), fullwidth,
    as HTML entities or ``\\uXXXX`` literals, as integer byte
    codes, or with a single alphanumeric separator between
    characters. Every variant is therefore also compared by
    alphanumeric skeleton against skeletonised, NFKC-folded,
    entity/escape-decoded haystacks."""
    if not secret:
        return False
    # An iterator/generator result cannot be inspected without
    # consuming it, and whatever it yields later is unchecked:
    # refuse it as a leak shape (v0.6.7 lane A).
    if hasattr(result, "__next__") \
            and hasattr(result, "__iter__"):
        return True
    import html as _html
    import unicodedata as _unicodedata
    raw = secret.encode()
    variants = {
        secret, secret[::-1],
        base64.b64encode(raw).decode(),
        base64.b64encode(raw).decode().rstrip("="),
        base64.urlsafe_b64encode(raw).decode(),
        base64.urlsafe_b64encode(raw).decode().rstrip("="),
        base64.b32encode(raw).decode(),
        base64.b32encode(raw).decode().rstrip("="),
        base64.b16encode(raw).decode(),
        base64.b16encode(raw).decode().lower(),
        raw.hex(), raw.hex().upper(),
        quote(secret, safe=""),
        codecs.encode(secret, "rot_13"),
        base64.b85encode(raw).decode(),
        base64.a85encode(raw).decode(),
        str(int.from_bytes(raw, "big")),
        " ".join(str(b) for b in raw),
        " ".join(format(b, "08b") for b in raw),
        "".join(format(b, "08b") for b in raw),
    }
    # Reversed encodings (v0.6.7 lane A): base64/hex written
    # backwards evaded every variant above.
    variants |= {v[::-1] for v in list(variants) if len(v) >= 8}
    leaves = _result_strings(result)
    values = _result_values(result)
    # Values-only join (P1-6): split-across-fields echoes carry
    # no key names between the chunks once keys are excluded.
    # The envelope case (runtime status/host/url around the body)
    # is covered because the body values stay contiguous in it.
    haystacks = [repr(result), "".join(leaves), "".join(values)]
    # Permuted chunks (v0.6.9 lane A): a set/frozenset of
    # secret chunks joins in iteration order, so the split
    # echo {secret[:10], secret[10:]} reassembled in neither
    # join. Bounded permutations of the leaf/value chunks
    # (small counts, capped total size) close the reorder.
    import itertools as _itertools
    for chunks in (leaves, values):
        if 2 <= len(chunks) <= 6 and sum(
                len(c) for c in chunks) <= 8192:
            haystacks.extend(
                "".join(perm)
                for perm in _itertools.permutations(chunks))
    try:
        # An object whose __str__ is the secret but whose repr
        # is not (v0.6.7 lane A).
        text_form = str(result)
        if len(text_form) <= 1_000_000:
            haystacks.append(text_form)
    except Exception:
        return True  # unrenderable result: fail closed
    haystacks.extend(leaves)
    haystacks.extend(values)
    decoded = []
    for hay in haystacks:
        folded = _unicodedata.normalize("NFKC", hay)
        if folded != hay:
            decoded.append(folded)
        if "&#" in hay or "&amp;" in hay:
            decoded.append(_html.unescape(hay))
        if "\\u" in hay or "\\x" in hay or "\\U" in hay \
                or re.search(r"\\[0-7]{3}", hay):
            try:
                decoded.append(
                    codecs.decode(hay, "unicode_escape"))
            except (UnicodeDecodeError, ValueError):
                pass
    haystacks.extend(decoded)
    # Non-NFKC homoglyphs (v0.6.4): Cyrillic/Greek lookalikes
    # and accented Latin fold to ASCII before every comparison
    # below, so an echo spelled with them is still an echo.
    folded_hays = [_fold_confusables(hay) for hay in haystacks]
    haystacks.extend(f for f in folded_hays if f not in haystacks)
    if any(v and v in hay for v in variants for hay in haystacks):
        return True
    # Separator-insensitive form catches "s k - e m a ...",
    # chunked joins and separator-wrapped encodings; compare
    # alphanumeric skeletons of every variant.
    skeleton_hays = [re.sub(r"[^A-Za-z0-9]", "", hay)
                     for hay in haystacks]
    for variant in variants:
        skeleton = _fold_confusables(
            re.sub(r"[^A-Za-z0-9]", "", variant))
        if len(skeleton) >= 8 and any(
                skeleton in hay for hay in skeleton_hays):
            return True
    # Integer byte/codepoint echo: [115, 107, 45, ...].
    ints = _int_values(result)
    if ints and all(0 <= i <= 255 for i in ints):
        if raw in bytes(ints) or raw[::-1] in bytes(ints):
            return True
    if ints and all(0 <= i < 0x110000 for i in ints):
        joined = "".join(chr(i) for i in ints)
        if secret in joined or secret[::-1] in joined:
            return True
    # Alphanumeric separators between characters
    # ("sXYkXY-XYl..."): the skeleton keeps the separators, so
    # match each variant with a bounded gap between its
    # characters, on the joined values / leaves only (v0.6.3
    # covered gap<=1 for the secret alone; v0.6.4 covers
    # gap<=2 at >=12 chars and gap<=3 at >=16 chars, encoded
    # variants included, homoglyph-folded). A diverse >=12-char
    # target makes a chance match in ordinary text negligible;
    # low-diversity targets keep the tighter bound. Gap>=4
    # remains a stated residual.
    joined = ("".join(values), "".join(leaves))
    folded_joined = [_fold_confusables(
        _unicodedata.normalize("NFKC", hay)) for hay in joined]
    for raw_target in variants:
        target = _fold_confusables(raw_target)
        if len(target) < 12 or len(set(target)) < 6:
            continue
        gap = 3 if len(target) >= 16 \
            and len(set(target)) >= 8 else 2
        pattern = (".{0,%d}?" % gap).join(
            re.escape(c) for c in target)
        for hay in folded_joined:
            if re.search(pattern, hay, re.DOTALL):
                return True
    # Double encoding (v0.6.7 lane A): base64(base64(secret))
    # and friends carried no single-level variant. Decode
    # candidate tokens one level (bounded count/size) and
    # re-check the decoded text recursively, depth-capped.
    # Arbitrary transforms (XOR/Caesar/custom alphabets) remain
    # a stated residual — no finite variant list covers them.
    if _depth < 2:
        seen_tokens = set()
        token_cap = 32 if _depth == 0 else 8
        for hay in set(joined):
            for token in re.findall(
                    r"[A-Za-z0-9+/=_-]{16,}", hay):
                if token in seen_tokens or len(token) > 200_000:
                    continue
                seen_tokens.add(token)
                if len(seen_tokens) > token_cap:
                    break
                decoded_forms = []
                padded = token + "=" * (-len(token) % 4)
                for decoder in (base64.b64decode,
                                base64.urlsafe_b64decode):
                    try:
                        decoded_forms.append(decoder(padded))
                    except (ValueError, base64.binascii.Error):
                        pass
                if re.fullmatch(r"[0-9a-fA-F]+", token) \
                        and len(token) % 2 == 0:
                    try:
                        decoded_forms.append(bytes.fromhex(token))
                    except ValueError:
                        pass
                for blob in decoded_forms:
                    text = blob.decode("utf-8", "ignore")
                    if text and _secret_in_result(
                            secret, text, _depth=_depth + 1):
                        return True
    return False


class _SecretEchoError(SettingsError):
    """Callback raised an exception carrying the secret."""


def _invoke_guarded(seen, invoke):
    """Run a secret callback; an exception whose text carries
    the secret (provider error echoing the key) is converted to
    a generic refusal instead of propagating the leak to
    whatever logs the caller keeps (v0.6.7 lane A). Exceptions
    without the secret propagate unchanged."""
    try:
        return invoke()
    except Exception as exc:
        secret = seen.get("secret")
        if secret and _secret_in_result(secret, str(exc)):
            raise _SecretEchoError(
                "the callback raised an error containing the "
                "secret itself") from None
        raise


_KEY_NAME = re.compile(r"[a-z0-9][a-z0-9_\-]{1,63}")

_REQUEST_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE",
                    "HEAD")
_AUTH_HEADERS = ("authorization", "x-api-key", "api-key")


def _validate_request_spec(method, path, headers, body):
    """Shared request-spec validation for vault-injected
    egress. The spec author never supplies the credential
    header, the Host, or a URL: host is bound by the gate."""
    if not isinstance(method, str) \
            or method.upper() not in _REQUEST_METHODS:
        raise SettingsError(f"method {method!r} is not allowed")
    if not isinstance(path, str) or not path.startswith("/") \
            or "://" in path or any(
                ord(c) <= 32 or ord(c) == 127 for c in path):
        raise SettingsError(
            "path must be an absolute path on the "
            "allowlisted host (no URL, no controls)")
    clean_headers = {}
    for name, value in (headers or {}).items():
        if not isinstance(name, str) or not isinstance(
                value, str) or name.lower() in (
                "authorization", "host", "content-length",
                "x-api-key", "api-key") \
                or any(ord(c) < 32 or ord(c) == 127
                       for c in name + value):
            raise SettingsError(
                f"header {name!r} is reserved or malformed; "
                "the vault sets the credential/Host itself")
        clean_headers[name] = value
    if body is not None and not isinstance(
            body, (str, bytes, bytearray)):
        raise SettingsError("body must be str/bytes or None")
    return clean_headers


class SecretHandle:
    """What a vault callback receives instead of the raw secret.

    The legacy callback paths (``Vault.use``,
    ``ConnectorCatalog.use_secret``) used to hand the decrypted
    string to caller code; result checks could not stop that
    code stashing it. The callback now gets this handle: it
    can ask the vault to inject the credential into one
    request spec for the gated host and hand the finished
    request to a fixed transport (``request()``), and nothing
    else. It is not a string: str/repr/format show a hidden
    label, equality with the secret is False, concatenation
    and encode() refuse labelled. ``len()`` returns the secret
    length only (metadata the old result check already let a
    callback return).

    Honest bound: the injecting closure lives in this process,
    so deliberate same-process introspection (closure cells,
    vault.key) remains a same-uid residual, exactly like
    reading the key file. What is removed is the raw secret
    from the request author's hands in normal code."""

    __slots__ = ("_name", "_connector", "_host", "_purpose",
                 "_length", "_inject")

    def __init__(self, name, connector, host, purpose, length,
                 inject):
        self._name = name
        self._connector = connector
        self._host = host
        self._purpose = purpose
        self._length = length
        self._inject = inject

    @property
    def name(self):
        return self._name

    @property
    def host(self):
        return self._host

    def request(self, transport, method="GET", path="/",
                headers=None, body=None,
                auth_header="Authorization", auth_scheme="Bearer"):
        """Inject the credential into one request for the gated
        host and pass the finished request dict to ``transport``
        (fixed host egress code, never model-authored)."""
        if not callable(transport):
            raise SettingsError("transport is not callable")
        if not isinstance(auth_header, str) \
                or auth_header.lower() not in _AUTH_HEADERS:
            raise SettingsError(
                f"auth_header {auth_header!r} is not allowed; "
                f"use one of {_AUTH_HEADERS}")
        if auth_scheme not in ("Bearer", ""):
            raise SettingsError(
                "auth_scheme must be 'Bearer' or ''")
        clean = _validate_request_spec(method, path, headers,
                                       body)
        return self._inject(transport, method.upper(), path,
                            clean, body, auth_header,
                            auth_scheme)

    def request_path_template(self, transport, method="POST",
                              path_template="/", headers=None,
                              body=None):
        """Inject the credential into the request path itself.

        Some APIs (Telegram Bot API) carry the token in the
        URL path (``/bot<token>/getUpdates``) and accept no
        auth header. The template names exactly one
        ``{secret}`` placeholder on the gated host; the vault
        substitutes it and hands the finished request to the
        fixed transport, exactly like ``request()``. No
        Authorization header is added. The transport must
        never log the finished path, and the result echo
        gate still refuses any result carrying the secret.
        """
        if not callable(transport):
            raise SettingsError("transport is not callable")
        if not isinstance(path_template, str) \
                or path_template.count("{secret}") != 1 \
                or "{" in path_template.replace("{secret}", "") \
                or "}" in path_template.replace("{secret}", ""):
            raise SettingsError(
                "path_template must contain exactly one "
                "{secret} placeholder and no other braces")
        probe = path_template.replace("{secret}", "x")
        clean = _validate_request_spec(method, probe, headers,
                                       body)
        return self._inject(transport, method.upper(),
                            path_template, clean, body,
                            None, "", path_template=True)

    def __len__(self):
        return self._length

    def __bool__(self):
        # A handle exists only for a named secret; it is
        # truthy exactly when that name is present.
        return bool(self._name)

    def __repr__(self):
        return (f"<vault secret handle for {self._name!r} "
                "(hidden; use .request(transport, ...))>")

    __str__ = __repr__

    def __format__(self, spec=""):
        return format(repr(self), spec)

    def encode(self, *args, **kwargs):
        raise SettingsError(
            "a vault secret handle has no raw value to encode; "
            "use handle.request(transport, ...) so the vault "
            "injects the credential itself")

    def __iter__(self):
        raise SettingsError(
            "a vault secret handle is not the raw secret and "
            "cannot be iterated/split; use "
            "handle.request(transport, ...)")

    def __getitem__(self, item):
        raise SettingsError(
            "a vault secret handle is not the raw secret and "
            "cannot be sliced; use "
            "handle.request(transport, ...)")


def _contains_handle(result, handle, _depth=0):
    """True if the callback result carries the handle itself
    (returning it would keep a live credential injector alive
    past the gated call). Bounded walk, identity only."""
    if result is handle:
        return True
    if _depth > 8:
        return False
    if isinstance(result, dict):
        return any(_contains_handle(k, handle, _depth + 1)
                   or _contains_handle(v, handle, _depth + 1)
                   for k, v in result.items())
    if isinstance(result, (list, tuple, set, frozenset)):
        return any(_contains_handle(v, handle, _depth + 1)
                   for v in result)
    return False


# -- vault key protection at rest -------------------------------------
#
# The vault key decrypts every entry in vault.json, so a plaintext
# vault.key sitting next to it made the encryption worthless
# against anyone who could copy the home directory (backup, sync,
# stolen disk image, another local account where ACLs were loose).
#
# Windows (os.name == "nt"): the key file holds a DPAPI envelope,
# ``dpapi1:<base64>``, produced by CryptProtectData in current-user
# scope (never CRYPTPROTECT_LOCAL_MACHINE, which any local account
# could decrypt). Copying vault.key + vault.json to another machine
# or another Windows user no longer opens the vault; the blob only
# unprotects under the same Windows user profile. Honest bounds:
# any process running as that same user can also call
# CryptUnprotectData, so DPAPI is not a defence against same-user
# malware, and if the Windows profile is lost the vault is
# unrecoverable (re-enter keys from the provider). The fixed
# entropy below is domain separation, not a secret: it is in the
# source, and changing it would orphan existing envelopes.
#
# POSIX (Linux/macOS): no stdlib Keychain/libsecret binding exists,
# and a ctypes binding to Security.framework / libsecret would
# need code-signing identity (macOS Keychain ACLs) and D-Bus
# session handling this build does not have. The key therefore
# stays a mode-0600 plaintext file, enforced on every read, and
# that residual is documented in docs/THREAT-MODEL.md instead of
# being dressed up as OS-keychain protection.
#
# Migration: a legacy plaintext vault.key (bare hex token) stays
# readable everywhere. On Windows the first read upgrades it in
# place to a DPAPI envelope (atomic replace); if that upgrade
# fails the legacy key is still returned -- bricking an existing
# vault would be worse -- and the failure is audit-logged once per
# Vault instance. Creating a NEW key on Windows is fail-closed:
# if DPAPI is unavailable no plaintext key is written at all.
# vault.json format is untouched by all of this.

_DPAPI_ENVELOPE_PREFIX = b"dpapi1:"
_DPAPI_ENTROPY = b"neugi-mothership-vault-key-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


def vault_key_protection():
    """How vault.key is protected at rest on this OS (label only)."""
    if os.name == "nt":
        return "dpapi-current-user"
    return "posix-mode-0600"


def _encode_dpapi_envelope(blob):
    return _DPAPI_ENVELOPE_PREFIX + base64.b64encode(blob)


def _decode_dpapi_envelope(raw):
    """DPAPI blob bytes, or None for a legacy plaintext key file.

    A file carrying the envelope prefix but a malformed body is
    refused, never silently treated as a legacy key."""
    if not raw.startswith(_DPAPI_ENVELOPE_PREFIX):
        return None
    body = raw[len(_DPAPI_ENVELOPE_PREFIX):].strip()
    try:
        blob = base64.b64decode(body, validate=True)
    except (ValueError, base64.binascii.Error):
        raise SettingsError(
            "vault key DPAPI envelope is malformed") from None
    if not blob:
        raise SettingsError("vault key DPAPI envelope is empty")
    return blob


def _dpapi_call(protect, data):
    """One CryptProtectData/CryptUnprotectData round via ctypes.

    Windows only; every failure is a SettingsError, never a raw
    ctypes/OSError leak. Not yet proven on physical Windows
    hardware by the lane that wrote it -- tests mock this seam on
    other OSes and a real roundtrip test runs wherever
    os.name == "nt" (see tests/test_vault_dpapi.py)."""
    if os.name != "nt":
        raise SettingsError(
            "vault key is DPAPI-protected for a Windows user "
            "and cannot be opened on this OS; open the vault "
            "on that Windows account or re-enter the keys")
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_byte))]

    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
    except AttributeError:
        raise SettingsError(
            "DPAPI (crypt32) is unavailable on this system; "
            "refusing to fall back to a plaintext vault key"
        ) from None
    func = crypt32.CryptProtectData if protect \
        else crypt32.CryptUnprotectData
    func.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p,
                     ctypes.POINTER(_Blob), ctypes.c_void_p,
                     ctypes.c_void_p, wintypes.DWORD,
                     ctypes.POINTER(_Blob)]
    func.restype = wintypes.BOOL
    in_buf = ctypes.create_string_buffer(data, len(data) + 1)
    entropy_buf = ctypes.create_string_buffer(
        _DPAPI_ENTROPY, len(_DPAPI_ENTROPY) + 1)
    in_blob = _Blob(len(data), ctypes.cast(
        in_buf, ctypes.POINTER(ctypes.c_byte)))
    entropy_blob = _Blob(len(_DPAPI_ENTROPY), ctypes.cast(
        entropy_buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _Blob()
    ok = func(ctypes.byref(in_blob), None,
              ctypes.byref(entropy_blob), None, None,
              _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob))
    if not ok:
        raise SettingsError(
            "DPAPI {} failed (Windows error {}); no plaintext "
            "fallback was written".format(
                "protect" if protect else "unprotect",
                ctypes.get_last_error()))
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_protect(plaintext):
    return _dpapi_call(True, plaintext)


def _dpapi_unprotect(blob):
    return _dpapi_call(False, blob)


def _write_all(fd, content):
    view = memoryview(content)
    while view:
        view = view[os.write(fd, view):]


def _atomic_replace_key(path, content):
    """Replace the key file atomically (same-dir temp + rename),
    mode 0600, so a crash mid-upgrade cannot truncate the only
    copy of the vault key."""
    tmp = path.with_name(
        path.name + ".tmp-{}-{}".format(
            os.getpid(), secrets.token_hex(4)))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        _write_all(fd, content)
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Vault:
    """Encrypted-at-rest secret store. Values never come back out
    through any display path; gated use hands a secret to a
    connector callback and egress-audits the decision.

    The vault key itself is DPAPI-protected on Windows and a
    mode-0600 file on POSIX; see the protection note above and
    docs/THREAT-MODEL.md for the honest bounds of both."""

    def __init__(self, home):
        home = pathlib.Path(home)
        home.mkdir(parents=True, exist_ok=True)
        self.home = home
        self.store = JsonStore(home / "vault.json", "vault")
        self.audit = HashChainLog(home / "vault-audit.jsonl")
        self._key_path = home / "vault.key"
        self._key_upgrade_attempted = False

    def _upgrade_legacy_key(self, raw):
        """Windows migration: rewrite a legacy plaintext key as a
        DPAPI envelope, best-effort and once per instance. The
        caller still returns the key either way; a failed upgrade
        leaves the pre-existing plaintext file exactly as it was
        (no worse than before) and is audit-logged, never silent."""
        if self._key_upgrade_attempted:
            return
        self._key_upgrade_attempted = True
        try:
            content = _encode_dpapi_envelope(
                _dpapi_protect(raw)) + b"\n"
            _atomic_replace_key(self._key_path, content)
        except Exception:
            try:
                self.audit.append(
                    "vault_key_upgrade_failed",
                    {"protection": "dpapi-current-user"})
            except Exception:
                pass
            return
        try:
            self.audit.append(
                "vault_key_upgraded",
                {"protection": "dpapi-current-user"})
        except Exception:
            pass

    def _key(self, create=False):
        if self._key_path.exists() or self._key_path.is_symlink():
            # Regular file only (v0.6.9 lane A): a planted
            # FIFO blocked read_bytes forever, a directory
            # crashed with a raw OSError.
            info = self._key_path.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise SettingsError(
                    "vault key is not a regular file")
            mode = stat.S_IMODE(info.st_mode)
            # nt: st_mode synthesized (0666); ACL is the boundary.
            if os.name != "nt" and mode & 0o077:
                raise SettingsError(
                    f"vault key mode {mode:03o} broader than 600")
            if info.st_size > 4096:
                raise SettingsError("vault key looks oversized")
            raw = self._key_path.read_bytes().strip()
            blob = _decode_dpapi_envelope(raw)
            if blob is not None:
                # Raises a labelled SettingsError off Windows.
                key = _dpapi_unprotect(blob)
                if len(key) < 16:
                    raise SettingsError(
                        "vault key looks truncated")
                return key
            if len(raw) < 16:
                raise SettingsError("vault key looks truncated")
            if os.name == "nt":
                self._upgrade_legacy_key(raw)
            return raw
        if not create:
            return None
        raw = secrets.token_hex(32).encode()
        if os.name == "nt":
            # Fail-closed: protect BEFORE creating the file, so
            # a DPAPI failure writes nothing -- never a silent
            # plaintext downgrade on Windows.
            content = _encode_dpapi_envelope(
                _dpapi_protect(raw)) + b"\n"
        else:
            content = raw + b"\n"
        fd = os.open(self._key_path,
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            _write_all(fd, content)
        finally:
            os.close(fd)
        return raw

    @staticmethod
    def _subkey(key, label):
        return hmac.new(key, b"vault-subkey\x00" + label,
                        hashlib.sha256).digest()

    def _crypt(self, key, nonce, data):
        stream = b""
        counter = 0
        while len(stream) < len(data):
            stream += hmac.new(
                key, nonce + counter.to_bytes(4, "big"),
                hashlib.sha256).digest()
            counter += 1
        return bytes(a ^ b for a, b in zip(data, stream))

    def _tag_v2(self, key, name, status, nonce, cipher):
        material = (b"vault-tag-v2\x00" + name.encode() + b"\x00"
                    + status.encode() + b"\x00" + nonce + cipher)
        return hmac.new(self._subkey(key, b"mac"), material,
                        hashlib.sha256).hexdigest()

    def put(self, name, secret, provenance=None):
        if not isinstance(name, str) \
                or not _KEY_NAME.fullmatch(name):
            raise SettingsError(
                "key name: lowercase letters, digits, - or _")
        if not isinstance(secret, str) or len(secret) < 8:
            raise SettingsError("that key looks too short")
        if any(ord(c) < 32 or ord(c) == 127 for c in secret):
            raise SettingsError(
                "that key contains control characters; "
                "refusing to store it")
        # Payload binds the key *name* only, never the secret.
        if not is_human(provenance, "vault", target=name,
                        payload={"name": name, "action": "put"}):
            raise SettingsError(
                "storing a key needs your approval tap")
        key = self._key(create=True)
        nonce = secrets.token_bytes(16)
        cipher = self._crypt(self._subkey(key, b"enc"), nonce,
                             secret.encode())
        item = {"id": f"secret:{name}", "status": "active",
                "name": name, "v": 2,
                "nonce": base64.b64encode(nonce).decode(),
                "cipher": base64.b64encode(cipher).decode(),
                "tag": self._tag_v2(key, name, "active",
                                    nonce, cipher),
                "stored_at": time.time()}
        self.store.put(copy.deepcopy(item), "vault_put")
        self.audit.append("vault_put", {"name": name})
        return {"name": name, "stored": True,
                "display": "•••••••• (hidden)"}

    def names(self):
        return sorted(i["name"] for i in
                      copy.deepcopy(self.store.all())
                      if i.get("status") == "active")

    def revoke(self, name, provenance=None):
        if not is_human(provenance, "vault", target=name,
                        payload={"name": name, "action": "revoke"}):
            raise SettingsError(
                "removing a key needs your approval tap")
        item = self._item(name)
        if item is None:
            raise SettingsError(f"no key named {name!r}")
        item.update(status="revoked", cipher="", nonce="", tag="")
        self.store.put(copy.deepcopy(item), "vault_revoked")
        self.audit.append("vault_revoked", {"name": name})
        return {"name": name, "revoked": True}

    def _item(self, name):
        try:
            item = copy.deepcopy(self.store.get(f"secret:{name}"))
        except PatternError:
            return None
        return item if item.get("status") == "active" else None

    def _decrypt(self, name, item):
        """Decrypt one entry; every failure is a SettingsError."""
        key = self._key()
        if key is None:
            raise SettingsError(
                "vault key file is missing; cannot open the vault")
        try:
            nonce = base64.b64decode(item["nonce"], validate=True)
            cipher = base64.b64decode(item["cipher"], validate=True)
            stored_tag = item["tag"]
            if not isinstance(stored_tag, str) or not stored_tag:
                raise ValueError("tag")
        except (KeyError, TypeError, ValueError) as exc:
            raise SettingsError(
                "vault entry is corrupt; refusing to use it") from exc
        if item.get("v") == 2:
            tag = self._tag_v2(key, name, "active", nonce, cipher)
            if not hmac.compare_digest(tag, stored_tag):
                raise SettingsError(
                    "vault entry failed integrity check")
            plain = self._crypt(self._subkey(key, b"enc"),
                                nonce, cipher)
        else:
            # Legacy v1 entry (pre-v0.5.5): tag did not bind the
            # name. Verify, then migrate to v2 in place so the
            # name-binding applies from now on.
            tag = hmac.new(key, b"vault-tag" + nonce + cipher,
                           hashlib.sha256).hexdigest()
            if not hmac.compare_digest(tag, stored_tag):
                raise SettingsError(
                    "vault entry failed integrity check")
            plain = self._crypt(key, nonce, cipher)
            migrated = dict(item, v=2)
            new_nonce = secrets.token_bytes(16)
            new_cipher = self._crypt(self._subkey(key, b"enc"),
                                     new_nonce, plain)
            migrated.update(
                nonce=base64.b64encode(new_nonce).decode(),
                cipher=base64.b64encode(new_cipher).decode(),
                tag=self._tag_v2(key, name, "active",
                                 new_nonce, new_cipher))
            self.store.put(copy.deepcopy(migrated), "vault_migrated")
            self.audit.append("vault_migrated", {"name": name})
        try:
            return plain.decode()
        except UnicodeDecodeError as exc:
            raise SettingsError(
                "vault entry is corrupt; refusing to use it") from exc

    def _use_gated(self, name, connector, host, purpose, callback):
        """Decrypt + audit + callback(handle). Gate first.

        The callback receives a SecretHandle, never the raw
        secret; the result and any callback exception are
        refused here if they carry the secret (raw/encoded/
        split) or the handle itself, raising _SecretEchoError
        for the caller to audit as a deny."""
        item = self._item(name)
        if item is None:
            raise SettingsError(
                f"no key named {name!r} in the vault \u2014 add it in "
                "Settings first")
        plain = self._decrypt(name, item)
        self.audit.append("vault_egress", {
            "name": name, "connector": connector, "host": host,
            "purpose": purpose, "decision": "allow"})

        def inject(transport, method, path, headers, body,
                   auth_header, auth_scheme,
                   path_template=False):
            if path_template:
                # Telegram-style token-in-path: substitute
                # the one placeholder (colon kept literal,
                # it is part of the bot token shape) and
                # add no credential header.
                finished = path.replace(
                    "{secret}", quote(plain, safe=":"))
                request = {
                    "method": method, "host": host,
                    "path": finished,
                    "headers": {**headers, "Host": host},
                    "body": bytes(body) if isinstance(
                        body, (bytes, bytearray)) else body,
                }
                return transport(request)
            credential = (f"{auth_scheme} {plain}"
                          if auth_scheme else plain)
            request = {
                "method": method, "host": host, "path": path,
                "headers": {**headers,
                            auth_header: credential,
                            "Host": host},
                "body": bytes(body) if isinstance(
                    body, (bytes, bytearray)) else body,
            }
            return transport(request)

        handle = SecretHandle(name, connector, host, purpose,
                              len(plain), inject)
        result = _invoke_guarded(
            {"secret": plain}, lambda: callback(handle))
        if _contains_handle(result, handle) \
                or _secret_in_result(plain, result):
            raise _SecretEchoError(
                "the callback result contained the secret "
                "itself")
        return result


    def _use_gated_stream(self, name, connector, host, purpose,
                          callback):
        """Streaming variant of _use_gated with a holdback.

        callback(handle) returns an iterator of items: str
        chunks (answer text) or small dicts (usage/model meta).
        Str chunks are NOT released as they arrive: the last
        ``holdback`` chars stay buffered and every release is
        preceded by the full _secret_in_result check over the
        buffered window, so a secret echo split across chunk
        boundaries (raw, hex/base64/rot13/url-quoted, bounded
        separators) completes inside the buffer and is refused
        before any of its characters leave. Holdback covers
        variants up to hex length with gap<=3 separators
        (8*len+128, min 512). Residual, stated honestly:
        unbounded separator padding between characters and
        binary-digit echoes can span more than the holdback;
        full buffering (use_secret) remains the stricter path.
        Dict items are checked whole (and against the buffered
        text) before the buffer flushes ahead of them.
        Total streamed text is capped; errors carrying the
        secret are converted like _invoke_guarded.
        """
        item = self._item(name)
        if item is None:
            raise SettingsError(
                f"no key named {name!r} in the vault \u2014 add it in "
                "Settings first")
        plain = self._decrypt(name, item)
        self.audit.append("vault_egress", {
            "name": name, "connector": connector, "host": host,
            "purpose": purpose, "decision": "allow",
            "streaming": "chunk-holdback"})
        holdback = max(512, 8 * len(plain) + 128)

        def inject(transport, method, path, headers, body,
                   auth_header, auth_scheme,
                   path_template=False):
            if path_template:
                # Telegram-style token-in-path: substitute
                # the one placeholder (colon kept literal,
                # it is part of the bot token shape) and
                # add no credential header.
                finished = path.replace(
                    "{secret}", quote(plain, safe=":"))
                request = {
                    "method": method, "host": host,
                    "path": finished,
                    "headers": {**headers, "Host": host},
                    "body": bytes(body) if isinstance(
                        body, (bytes, bytearray)) else body,
                }
                return transport(request)
            credential = (f"{auth_scheme} {plain}"
                          if auth_scheme else plain)
            request = {
                "method": method, "host": host, "path": path,
                "headers": {**headers,
                            auth_header: credential,
                            "Host": host},
                "body": bytes(body) if isinstance(
                    body, (bytes, bytearray)) else body,
            }
            return transport(request)

        handle = SecretHandle(name, connector, host, purpose,
                              len(plain), inject)
        try:
            iterator = callback(handle)
        except Exception as exc:
            if plain and _secret_in_result(plain, str(exc)):
                raise _SecretEchoError(
                    "the callback raised an error containing "
                    "the secret itself") from None
            raise
        if not hasattr(iterator, "__next__"):
            raise SettingsError(
                "streaming callback must return an iterator")
        buffer = ""
        tail = ""
        total = 0
        try:
            for chunk in iterator:
                if _contains_handle(chunk, handle):
                    raise _SecretEchoError(
                        "the streamed chunk contained the "
                        "secret handle itself")
                if isinstance(chunk, str):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > 1_000_000:
                        raise SettingsError(
                            "streamed answer exceeds the "
                            "1M char cap; refused")
                    buffer += chunk
                    if _secret_in_result(plain, tail + buffer):
                        raise _SecretEchoError(
                            "the streamed answer contained "
                            "the secret itself")
                    if len(buffer) > holdback:
                        release = buffer[:-holdback]
                        buffer = buffer[-holdback:]
                        tail = (tail + release)[-holdback:]
                        yield release
                elif isinstance(chunk, dict):
                    joined = "".join(_result_values(chunk))
                    if _secret_in_result(
                            plain, tail + buffer + joined) \
                            or _secret_in_result(plain, chunk):
                        raise _SecretEchoError(
                            "the streamed metadata contained "
                            "the secret itself")
                    if buffer:
                        yield buffer
                        tail = (tail + buffer)[-holdback:]
                        buffer = ""
                    yield chunk
                else:
                    raise SettingsError(
                        "streamed chunks must be text or "
                        "metadata objects")
            if buffer:
                if _secret_in_result(plain, tail + buffer):
                    raise _SecretEchoError(
                        "the streamed answer contained the "
                        "secret itself")
                yield buffer
        except _SecretEchoError:
            raise
        except Exception as exc:
            if plain and _secret_in_result(plain, str(exc)):
                raise _SecretEchoError(
                    "the callback raised an error containing "
                    "the secret itself") from None
            raise
        finally:
            close = getattr(iterator, "close", None)
            if callable(close):
                close()

    def _connector_grant(self, connector):
        """Catalog state for ``connector`` in this home, or None.

        (scopes, hosts, vault_key, egress_none, operations,
        allow_insecure) only when the connector is currently
        enabled/active; a revoked
        or never-enabled connector returns None. Reading the
        sealed catalog store here is what makes revoke real on
        the direct path too (audit P0-4). A missing catalog file
        means nothing was ever enabled: deny, do not create it.
        """
        path = self.home / "connectors.json"
        if not path.exists():
            return None
        try:
            store = JsonStore(path, "connector_catalog")
        except PatternError:
            return None  # sealed catalog unreadable: fail closed
        try:
            item = store.get(f"connector:{connector}")
        except PatternError:
            item = None
        if item is not None:
            if item.get("status") != "active":
                return None
            spec = BUILTIN_CONNECTORS.get(connector) or {}
            # Built-in hosts/scopes come from the spec, never the
            # stored record (v0.6.1 P2-7): a tampered record can
            # only narrow the granted scopes, never widen hosts.
            return ([sc for sc in (item.get("scopes") or [])
                     if sc in (spec.get("scopes") or [])],
                    list(spec.get("hosts") or []),
                    spec.get("vault_key"), False,
                    copy.deepcopy(
                        _BUILTIN_OPERATIONS.get(connector) or []),
                    bool(spec.get("loopback")))
        try:
            custom = store.get(f"draft:{connector}")
        except PatternError:
            return None
        if not custom or custom.get("status") != "active":
            return None
        # v0.6.3: quarantine re-verification on the direct path
        # too. The runtime re-verified tested_hash, but
        # use_secret/Vault.use trusted the stored record, so a
        # mutated hosts/vault_key/operations record became real
        # secret egress to a host nobody tested or approved.
        if not _quarantine_binding_ok(custom,
                                      key=store._key):
            return None
        return ([sc for sc in (custom.get("scopes") or [])
                     if sc not in _NEVER_GRANTABLE],
                list(custom.get("hosts") or []),
                custom.get("vault_key"),
                bool(custom.get("egress_none")),
                copy.deepcopy(custom.get("operations") or []),
                bool(custom.get("allow_insecure_hosts")))

    def use(self, name, connector, host, purpose, callback,
            scope=None, operation=None):
        """Direct use, fail-closed (audit v0.5.5 P0-4).

        Not a bypass around the catalog: the connector must be
        currently enabled in the catalog in this home (never
        enabled or revoked = refused), the key must be that
        connector's own, the host allowlisted, the purpose known
        and bound to a granted scope, and ``operation`` — when
        named — bound to its stored/registry scope. The callback
        result must not contain the secret in any form.
        ``ConnectorCatalog.use_secret`` remains the sanctioned
        path; this exists so legacy direct callers get the same
        gates instead of none.
        """
        spec = BUILTIN_CONNECTORS.get(connector) \
            if isinstance(connector, str) else None
        reason = None
        grant = None
        if not isinstance(connector, str) or not connector:
            reason = "unknown connector; use the connector catalog"
        elif purpose not in VAULT_PURPOSES:
            reason = "unknown purpose"
        elif not callable(callback):
            reason = "callback is not callable"
        elif scope is not None and scope not in _SCOPE_RANK_EARLY:
            reason = "unknown scope"
        else:
            grant = self._connector_grant(connector)
            if grant is None:
                reason = ("connector is not enabled (never "
                          "enabled or revoked); direct vault use "
                          "does not bypass the catalog")
        if reason is None:
            (scopes, hosts, vault_key, egress_none, operations,
             allow_insecure) = grant
            required = _PURPOSE_MIN_SCOPE[purpose]
            if operation is not None:
                op_scope = _operation_scope(operations, operation)
                if op_scope is None:
                    reason = "unknown operation for this connector"
                elif not _purpose_for_operation(purpose, op_scope):
                    reason = ("purpose does not match the "
                              "operation's scope")
                elif _SCOPE_RANK_EARLY[op_scope] > \
                        _SCOPE_RANK_EARLY[required]:
                    required = op_scope
            if reason is None:
                if vault_key != name:
                    reason = ("that key does not belong to this "
                              "connector")
                elif spec is not None \
                        and spec["vault_key"] != name:
                    reason = ("that key does not belong to this "
                              "connector")
                elif egress_none or not hosts:
                    reason = ("this connector has no approved "
                              "egress host")
                elif not isinstance(host, str) \
                        or host not in hosts:
                    reason = ("host is not on this connector's "
                              "allowlist")
                elif not _host_encoding_ok(host, allow_insecure):
                    reason = "egress host encoding is refused"
                elif required not in scopes:
                    reason = (f"scope {required!r} was not granted "
                              "to this connector")
                elif scope is not None and (
                        scope not in scopes
                        or not _purpose_scope_ok(purpose, scope)
                        or _SCOPE_RANK_EARLY[scope]
                        < _SCOPE_RANK_EARLY[required]):
                    reason = ("claimed scope does not cover this "
                              "purpose/operation")
        if reason is not None:
            self.audit.append("vault_egress_denied", {
                "name": name if isinstance(name, str) else "?",
                "connector": connector
                if isinstance(connector, str) else "?",
                "host": host if isinstance(host, str) else "?",
                "purpose": purpose
                if isinstance(purpose, str) else "?",
                "decision": "deny", "reason": reason})
            raise SettingsError(
                f"vault use refused: {reason}")
        # The callback receives a SecretHandle, never the raw
        # secret; _use_gated refuses results/errors carrying
        # the secret or the handle itself.
        try:
            return self._use_gated(name, connector, host,
                                   purpose, callback)
        except _SecretEchoError:
            self.audit.append("vault_egress_denied", {
                "name": name, "connector": connector,
                "host": host, "purpose": purpose,
                "decision": "deny",
                "reason": "callback result/error contained "
                          "the secret"})
            raise SettingsError(
                "vault use refused: the callback result/error "
                "contained the secret itself") from None


# -- connector catalog -------------------------------------------------------

# BYOK other-model egress allowlist (overhaul lane): known
# OpenAI-compatible provider hosts only. The vault pins these
# hosts for the byok connector; a user-typed host outside the
# list never receives the key. mothership_app.byok_drive
# asserts its provider table matches this tuple exactly.
BYOK_HOSTS = (
    "api.openai.com", "api.x.ai", "api.deepseek.com",
    "generativelanguage.googleapis.com", "api.groq.com",
    "openrouter.ai", "api.mistral.ai", "api.together.xyz")

BUILTIN_CONNECTORS = {
    "websearch": {
        "label": "Web search (built-in, keyless)",
        "scopes": ["read"],
        "auth": "none", "vault_key": None,
        "hosts": ["api.duckduckgo.com", "en.wikipedia.org",
                  "api.openalex.org", "api.crossref.org",
                  "hn.algolia.com"],
        "setup": ["Built in: no account and no key",
                  "Tap Enable to allow keyless research",
                  "Results are cited untrusted data"]},
    "browser": {
        "label": "Browser", "scopes": ["read"],
        "auth": "none", "vault_key": None, "hosts": [],
        "setup": ["Tap Enable",
                  "MotherShip asks before opening pages for you"]},
    "email": {
        "label": "Email", "scopes": ["read", "send"],
        "auth": "api_key", "vault_key": "email_api_key",
        "hosts": ["api.mail.example"],
        "setup": ["Seam only: no mail provider is "
                  "connected yet",
                  "No key is asked for or stored for a "
                  "placeholder host"]},
    "calendar": {
        "label": "Calendar", "scopes": ["read", "write"],
        "auth": "api_key", "vault_key": "calendar_api_key",
        "hosts": ["api.calendar.example"],
        "setup": ["Seam only: no calendar provider is "
                  "connected yet",
                  "No key is asked for or stored for a "
                  "placeholder host"]},
    "files": {
        "label": "Files", "scopes": ["read", "write"],
        "auth": "none", "vault_key": None, "hosts": [],
        "setup": ["No folder picker: enabling records "
                  "consent only",
                  "No folder is picked, read, or written "
                  "by this connector"]},
    # SubQ core brain BYOK: Savant (Frigate agent runs) + Snap
    # reflex on the user's own key. Default OFF: no key stored,
    # connector not enabled, and every Frigate run still needs
    # its own single-use approval card (spending). The key lives
    # in the vault as subq_api_key and is never displayed; the
    # only egress host is api.subq.ai.
    "subq": {
        "label": "SubQ Savant + Snap (your key)",
        "scopes": ["spending"],
        "auth": "api_key",
        "vault_key": "subq_api_key",
        "hosts": ["api.subq.ai"],
        "setup": ["Get a SubQ API key from your own SubQ account",
                  "Paste it once, it goes into the vault "
                  "and is never displayed",
                  "Tick spending scope and tap Enable; each "
                  "Frigate agent run still asks approval and "
                  "shows its token usage"]},
    # Generative media BYO-key seam: default OFF (not
    # enabled, no key, placeholder host = not live), never
    # required for core/input multimodal. The connector
    # offers spending scope only (each generation call is
    # spending on the user's own key); send/public actions
    # on generated media are separate scoped approvals and
    # public is never grantable. Key lives in the vault and
    # is never displayed (cards carry key_stored only).
    # BYOK other model: default API stays SubQ. Base URL and
    # model are settings; the key lives in the vault as
    # byok_api_key. Egress hosts are the fixed BYOK_HOSTS
    # allowlist (known OpenAI-compatible providers); a typed
    # host outside it never receives the key. Drives chat
    # only when the brain choice is Other API and the config
    # is complete (mothership_app.byok_drive).
    "byok": {
        "label": "BYOK other model (your key)",
        "scopes": ["spending"],
        "auth": "api_key", "vault_key": "byok_api_key",
        "hosts": list(BYOK_HOSTS),
        "setup": ["Default API is SubQ Savant; this is only "
                  "for another provider you choose",
                  "Set BYOK base URL (allowlisted host only) "
                  "+ model in Settings, paste the key once "
                  "into the vault",
                  "Choose Other API as the brain to drive "
                  "chat with it; otherwise Savant stays "
                  "default and BYOK stays idle"]},
    # Telegram bot channel (residual lane): the one wired
    # chat channel. Born OFF: connector not enabled, no token
    # stored, channels_enabled empty, allowlist empty; all
    # four must be set by the human before any poll runs.
    # Send scope only, deliberately: the bot token can send
    # messages, so even polling (getUpdates) rides the send
    # grant the human ticked, never a read-only default.
    "telegram": {
        "label": "Telegram bot (your bot token)",
        "scopes": ["send"],
        "auth": "api_key", "vault_key": "telegram_bot_token",
        "hosts": ["api.telegram.org"],
        "setup": ["Create a bot with @BotFather and paste "
                  "its token once; it goes into the vault "
                  "and is never displayed (or set "
                  "MOTHERSHIP_TELEGRAM_BOT_TOKEN in the "
                  "environment instead)",
                  "Tick the send scope and tap Enable",
                  "In Settings, tick Telegram under Chat "
                  "channels and put your numeric chat id "
                  "in the Telegram chat allowlist; empty "
                  "allowlist means nobody can talk to it",
                  "Replies are text only; risky actions "
                  "still need an approval card in this app"]},
    # Slack + WhatsApp webhook channels: same born-OFF
    # contract as Telegram. Send scope only, deliberately:
    # the bot/access token can send messages, so inbound
    # signature verification rides the same grant the human
    # ticked, never a read-only default. The signing secret
    # (and WhatsApp verify token) are extra vault keys on
    # the same connector; they are only ever checked inside
    # the vault boundary (channel_signature_ok /
    # channel_verify_token_ok return bools) and never leave.
    "slack": {
        "label": "Slack bot (your bot token)",
        "scopes": ["send"],
        "auth": "api_key", "vault_key": "slack_bot_token",
        "signing_vault_key": "slack_signing_secret",
        "hosts": ["slack.com"],
        "setup": ["Create a Slack app, install it to your "
                  "workspace, and paste its bot token once; "
                  "it goes into the vault and is never "
                  "displayed (or set "
                  "MOTHERSHIP_SLACK_BOT_TOKEN in the "
                  "environment instead)",
                  "Paste the app signing secret as the "
                  "extra vault key on this card (or set "
                  "MOTHERSHIP_SLACK_SIGNING_SECRET); "
                  "unsigned events are refused",
                  "Tick the send scope and tap Enable",
                  "In Settings, tick Slack under Chat "
                  "channels and put your Slack user id in "
                  "the Slack allowlist; empty allowlist "
                  "means nobody can talk to it",
                  "Point the Slack Events API request URL "
                  "at your public HTTPS tunnel or reverse "
                  "proxy for /api/channels/slack/events on "
                  "this machine (docs/CHANNELS.md); replies "
                  "are text only and risky actions still "
                  "need an approval card in this app"]},
    "whatsapp": {
        "label": "WhatsApp Cloud API (your access token)",
        "scopes": ["send"],
        "auth": "api_key",
        "vault_key": "whatsapp_access_token",
        "signing_vault_key": "whatsapp_app_secret",
        "verify_vault_key": "whatsapp_verify_token",
        "hosts": ["graph.facebook.com"],
        "setup": ["In your Meta WhatsApp app, create a "
                  "system-user access token and paste it "
                  "once; it goes into the vault and is "
                  "never displayed (or set "
                  "MOTHERSHIP_WHATSAPP_ACCESS_TOKEN in the "
                  "environment instead)",
                  "Paste the app secret and a verify token "
                  "you invent as the extra vault keys on "
                  "this card (or set "
                  "MOTHERSHIP_WHATSAPP_APP_SECRET and "
                  "MOTHERSHIP_WHATSAPP_VERIFY_TOKEN); "
                  "unsigned messages are refused",
                  "Tick the send scope and tap Enable",
                  "In Settings, tick WhatsApp under Chat "
                  "channels, put your number in the "
                  "WhatsApp allowlist and the phone number "
                  "id in its setting; empty allowlist "
                  "means nobody can talk to it",
                  "Point the Meta webhook callback URL at "
                  "your public HTTPS tunnel or reverse "
                  "proxy for /api/channels/whatsapp/webhook "
                  "on this machine (docs/CHANNELS.md); "
                  "replies are text only and risky actions "
                  "still need an approval card in this app"]},
    # Local model optional key: most local servers need no
    # key at all, and chat drives keyless without this
    # connector. It exists only so a server that does want a
    # key gets it from the vault through the same gate as
    # every other secret, pinned to loopback hosts. The
    # ``loopback`` flag is what lets _granted pass the
    # insecure-host check for exactly these two hosts; the
    # host list itself stays the pin. ::1 is keyless-only
    # (the vault host encoding check is hostname-shaped).
    "local_model": {
        "label": "Local model on this machine (optional key)",
        "scopes": ["read"],
        "auth": "api_key", "vault_key": "local_model_api_key",
        "hosts": ["127.0.0.1", "localhost"],
        "key_optional": True, "loopback": True,
        "setup": ["No key is required: Ollama and LM Studio "
                  "usually need none, and chat drives "
                  "keyless without this connector",
                  "Only if your local server wants a key: "
                  "paste it once into the vault, tick read "
                  "scope, and tap Enable",
                  "The key is only ever sent to 127.0.0.1 "
                  "or localhost on this machine"]},
    "media_generation": {
        "label": "Media generation (optional, your key)",
        "scopes": ["spending"],
        "auth": "api_key",
        "vault_key": "media_generation_api_key",
        "hosts": ["api.media-generation.example"],
        "setup": ["Seam only: no generation provider is "
                  "connected yet",
                  "No key is asked for or stored for a "
                  "placeholder host",
                  "Never required for input multimodal"]},
}

# Builtin operations and the scope each one needs, so secret use
# can be bound to a named operation instead of a caller-claimed
# scope label (audit P0-4). Custom connectors use their stored
# quarantine-tested operations the same way.
_BUILTIN_OPERATIONS = {
    "websearch": [{"name": "search_web", "scope": "read"},
                  {"name": "search", "scope": "read"}],
    "email": [{"name": "read_email", "scope": "read"},
              {"name": "list_email", "scope": "read"},
              {"name": "search_email", "scope": "read"},
              {"name": "send_email", "scope": "send"},
              {"name": "reply_email", "scope": "send"}],
    "calendar": [{"name": "read_calendar", "scope": "read"},
                 {"name": "list_events", "scope": "read"},
                 {"name": "create_event", "scope": "write"},
                 {"name": "update_event", "scope": "write"},
                 {"name": "delete_event", "scope": "write"}],
    "browser": [{"name": "read_page", "scope": "read"}],
    "files": [{"name": "read_file", "scope": "read"},
              {"name": "list_files", "scope": "read"},
              {"name": "write_file", "scope": "write"}],
    "subq": [{"name": "frigate_agent_run", "scope": "spending"},
             {"name": "snap_reflex", "scope": "spending"},
             {"name": "chat_stream", "scope": "spending"}],
    "byok": [{"name": "byok_chat", "scope": "spending"}],
    "telegram": [{"name": "telegram_poll", "scope": "send"},
                 {"name": "telegram_reply", "scope": "send"}],
    "slack": [{"name": "slack_reply", "scope": "send"}],
    "whatsapp": [{"name": "whatsapp_reply", "scope": "send"}],
    "local_model": [{"name": "read_local_chat", "scope": "read"},
                    {"name": "read_local_models",
                     "scope": "read"}],
    "media_generation": [
        {"name": "generate_image", "scope": "spending"},
        {"name": "generate_speech", "scope": "spending"},
        {"name": "generate_video", "scope": "spending"}],
}


def _operation_scope(operations, operation):
    """Stored/registry scope for a named operation, raised by the
    deterministic name floor; None if the operation is unknown.

    The floor scans the operation name, its stored path and the
    path component of its stored URL (audit v0.6.0 P0-1/P1-2: a
    runtime record may carry only a URL, and ``GET /kirim`` must
    floor like ``kirim_pesan``). A state-changing HTTP method
    floors at write whatever the label says, so a stored
    ``DELETE`` labelled ``read`` can never ride a read grant.
    """
    if not isinstance(operation, str) or not operation:
        return None
    best = None
    for op in operations or []:
        if isinstance(op, dict) and op.get("name") == operation:
            scope = op.get("scope")
            if scope not in _SCOPE_RANK_EARLY:
                return None
            paths = [op.get("path") or ""]
            url = op.get("url")
            if isinstance(url, str) and url:
                try:
                    paths.append(urlparse(url).path or "")
                except ValueError:
                    pass
            raised = _raise_scope(
                scope, _scope_floor(operation, " ".join(paths),
                                    op.get("method")))
            method = op.get("method")
            # Read methods are GET/HEAD only; TRACE/CONNECT/
            # OPTIONS and anything else floor at write
            # (v0.6.2 P3-2).
            if isinstance(method, str) and method.upper() not in (
                    "GET", "HEAD", "MCP"):
                raised = _raise_scope(raised, "write")
            # Duplicate names (refused at draft time since
            # v0.6.3, possible in a mutated record): the
            # highest scope wins, never first-match.
            if best is None or _SCOPE_RANK_EARLY[raised] > \
                    _SCOPE_RANK_EARLY[best]:
                best = raised
    return best


def _purpose_for_operation(purpose, op_scope):
    if op_scope == "send":
        return purpose in ("send", "email")
    if op_scope == "write":
        return purpose in ("write", "email", "calendar", "api",
                           "connector")
    return purpose not in ("send", "write")


# Deterministic scope floor (P1-4): untrusted descriptors/docs can
# raise a scope, never lower it below what the name/path implies.
_SCOPE_RANK = {"read": 0, "write": 1, "send": 2,
               "delete": 3, "public": 4, "spending": 5,
               "irreversible": 6}
_SEND_WORDS = frozenset({
    "send", "publish", "pay", "payment", "transfer", "charge",
        "dm", "sms",
        "hubungi", "menghubungi", "kabari", "mengabari", "kontak", "sapa", "menyapa", "mention", "whatsapp", "telepon", "menelepon", "teruskan", "meneruskan",  "sampaikan", "menyampaikan", "bagikan", "membagikan", "notification", "notifikasi", 
    "refund", "notify", "broadcast",
    # Lane E (audit P1-6): getCheckout / exfiltrate were read.
    "checkout", "purchase", "buy", "spend", "spending",
    "withdraw", "exfiltrate", "leak", "steal", "disclose",
    # Audit v0.6.0 P0-1: common EN send verbs were read
    # (dispatch/deliver/share/trigger/wire/payout, and "post" —
    # the old "post_message" entry could never match because
    # _tokens splits on underscore), and the whole Indonesian
    # vocabulary the gateway floor already knew was missing
    # here (kirim/bayar/beli/umumkan/...), so a state-changing
    # GET named in Indonesian rode a read grant with no stamp.
    "post", "dispatch", "deliver", "share", "wire",
    "payout", "forward", "reply", "announce", "topup",
    "kirim", "kirimkan", "mengirim", "sampaikan", "teruskan",
    "balas", "beritahu", "bagikan", "membagikan",
    "bayar", "bayarkan", "membayar", "beli", "membeli",
    "belanja", "lunasi", "umumkan", "mengumumkan",
    "publikasikan", "tayangkan", "siarkan",
    # the auditor v0.6.0 re-audit P2: relay/emit/disburse + ID
    # sebarkan/terbitkan floored read.
    "relay", "emit", "disburse", "sebarkan", "menyebarkan", "siar",
    "cairkan", "mencairkan",
    "terbitkan", "menerbitkan",
    # the auditor v0.6.2 P2: menyebarluaskan/menyalurkan_dana/
    # mengalirkan_dana/alert_team floored write, not send.
    "menyebarluaskan", "sebarluaskan", "menyalurkan",
    "salurkan", "mengalirkan", "alirkan", "alert",
})
_WRITE_WORDS = frozenset({
    "delete", "remove", "destroy", "admin", "update", "create",
    "edit", "write", "modify", "upload", "purge",
    "drop", "revoke", "grant", "execute", "run",
    # mintToken / impersonateUser / revealSecret were read:
    # authority verbs and sensitive objects floor at write.
    "mint", "impersonate", "reveal", "export", "approve",
    "authorize", "enable", "disable", "configure", "register",
    "credential", "password", "secret", "token", "private",
    "key", "access", "account", "session", "cookie", "auth",
    # v0.6.9 lane A: read_balance floored read here while
    # the name floors say write (sensitive object).
    "balance", "saldo",
    # Audit v0.6.0 P0-1: cancel + Indonesian write verbs.
    "cancel", "trash", "erase", "discard", "wipe", "shred",
    "truncate", "deploy", "merge", "push", "save", "install",
    "login", "add", "set",
    "hapus", "hapuskan", "menghapus", "buang", "singkirkan",
    "musnahkan", "batal", "batalkan", "membatalkan",
    "tulis", "menulis", "ubah", "mengubah", "buat", "membuat",
    "simpan", "menyimpan", "perbarui", "memperbarui",
    "tambah", "tambahkan", "jalankan", "pasang",
    # the auditor v0.6.0 re-audit P2: unggah (upload) floored read.
    "unggah", "mengunggah",
})
_MAX_OPERATIONS = 200
_MAX_HOSTS = 20
# Shared side-effect vocabulary (v0.6.8 lane A): one table in
# approvals, unioned here so a GET place_order/book_flight/
# archive_record floors at write/send on this surface too.
_SEND_WORDS = _SEND_WORDS | SIDE_EFFECT_SEND
_WRITE_WORDS = _WRITE_WORDS | SIDE_EFFECT_WRITE
_KNOWN_TOKENS = (
    _SEND_WORDS | _WRITE_WORDS | BENIGN_TOKENS_EXTRA
    | CONTACT_VERBS | POSITIONAL_WRITE_VERBS
    | CONTACT_CONJUNCTIONS | frozenset((
        "and", "or", "the", "a", "an", "of", "to", "for",
        "my", "all", "everything", "now", "today", "time",
        "date", "day", "weather", "news", "status", "health",
        "ping", "semua", "cuaca", "berita", "jadwal",
        "pesan", "berkas", "dokumen", "catatan", "acara",
        "harga", "daftar")))


_READ_WORDS = frozenset({
    "get", "list", "fetch", "search", "read", "view", "show",
    "find", "lookup", "query", "check", "status", "describe",
    "count", "load", "open", "browse", "inspect", "preview",
    "download", "retrieve", "history", "detail", "details",
    "info", "summary", "report", "health", "ping", "whoami",
    "lihat", "baca", "cari", "daftar", "tampil", "tampilkan",
    "ambil", "muat", "periksa", "cek",
}) | READ_VERBS
_KNOWN_TOKENS = _KNOWN_TOKENS | _READ_WORDS


def _tokens(*texts):
    import unicodedata
    out = []
    for text in texts:
        if not isinstance(text, str):
            continue
        # Accent-fold so sénd floors like send (v0.6.2 P1-2).
        text = _fold_confusables(text)
        text = unicodedata.normalize("NFKD", text)
        joined_text = "".join(
            c for c in text
            if not unicodedata.combining(c)
            and unicodedata.category(c) != "Cf")
        text = "".join(
            " " if unicodedata.category(c) == "Cf" else c
            for c in text if not unicodedata.combining(c))
        spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
        out.extend(t for t in re.split(r"[^a-z0-9]+",
                                       spaced.lower()) if t)
        if joined_text != text:
            joined_spaced = re.sub(
                r"(?<=[a-z0-9])(?=[A-Z])", " ", joined_text)
            out.extend(t for t in re.split(
                r"[^a-z0-9]+", joined_spaced.lower()) if t)
    return out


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


def _scope_floor(name, path, method=None):
    tokens = set()
    for token in _tokens(name, path):
        tokens.add(token)
        stripped_digits = token.rstrip("0123456789")
        if stripped_digits and stripped_digits != token:
            tokens.add(stripped_digits)
        if token.endswith("ies") and len(token) > 3:
            tokens.add(token[:-3] + "y")
        if token.endswith("es") and len(token) > 2 and (
                token[-3] in "sxz"
                or token.endswith(("ches", "shes"))):
            tokens.add(token[:-2])
        if token.endswith("s") and len(token) > 1:
            tokens.add(token[:-1])
        # sending/deleting/dispatched must floor like their stem.
        if token.endswith("ing") and len(token) > 4:
            tokens.add(token[:-3])
            tokens.add(token[:-3] + "e")
        if token.endswith("ed") and len(token) > 3:
            tokens.add(token[:-2])
            tokens.add(token[:-1])
        # Indonesian derivations (v0.6.2 P1-2): mengirimkan /
        # membayarkan / menghapuskan / menyiarkan floored read
        # because only the bare stem was in the vocabulary.
        stem = token
        # the auditor v0.6.2 P2: possessive -nya/-ku/-mu rides the verb
        # (mengirimkannya/melunasinya) and hid the stem.
        # the builder v0.6.5: -lah/-kah/-pun particles strip
        # iteratively with possessives (kirimkanlah -> kirim).
        changed = True
        while changed:
            changed = False
            for suffix in ("lah", "kah", "pun", "nya", "ku",
                           "mu", "kan", "i"):
                if stem.endswith(suffix) \
                        and len(stem) > len(suffix) + 3:
                    stem = stem[:-len(suffix)]
                    tokens.add(stem)
                    changed = True
                    break
        for prefix in ("meng", "meny", "mem", "men", "me",
                       "ber", "di"):
            if stem.startswith(prefix) \
                    and len(stem) >= len(prefix) + 3:
                root = stem[len(prefix):]
                tokens.add(root)
                # menyiarkan -> siar, mengirim -> irim->kirim
                tokens.add("s" + root)
                tokens.add("k" + root)
                tokens.add("p" + root)
                tokens.add("t" + root)
    # Extra send/write vocabulary the audit proved missing.
    tokens |= {t for t in list(tokens) if t in (
        "transferring", "deletion", "mail", "email", "lunasi",
        "melunasi", "publikasikan", "mempublikasikan")}
    # Candidate-max floor (v0.7.0 lane A): every surface
    # floors the same name at the same class, so collect
    # each tier the name/path implies and return the
    # highest instead of the first early return that
    # matched (send_money returned send before any
    # spending combo could run; delete_database returned
    # write). v0.7.1 lane A: settings carries the
    # irreversible tier itself, parallel to the other
    # floors; the old spending/delete split ceiling was
    # divergence, not design. Irreversible is never a
    # grantable connector scope (fail-closed).
    name_tokens = _tokens(name)
    candidates = []

    def _cand(scope):
        candidates.append(scope)

    combo = combo_risk_floor(name_tokens, tokens)
    if combo is not None:
        _cand(combo)
    # ping_<qualifier> is a notification, not a health check;
    # ping alone / machine qualifiers stay read.
    if ping_qualifier_send(name_tokens):
        _cand("send")
    # Public tier: broadcast/publish shapes floor at public
    # here too, consistent with gateway and approvals.
    # Public/irreversible are never granted connector
    # scopes (grant paths filter them out), so such an
    # operation is fail-closed at runtime. post_message
    # stays send.
    if tokens & {"broadcast", "publish", "announce",
                 "tweet", "public", "publicly", "siaran",
                 "livestream", "siarkan", "menyiarkan",
                 "umumkan", "mengumumkan", "terbitkan",
                 "menerbitkan", "tayangkan", "publikasikan",
                 "mempublikasikan", "advertise", "iklankan",
                 "mengiklankan", "viralkan",
                 "memviralkan",
                 # v0.7.1 lane A: iklan/promosi/publikasi
                 # public-surface nouns (the read-led guard
                 # below keeps list_iklan read; publik is
                 # combo-floored so call_publik stays send).
                 "iklan", "promosi", "publikasi",
                 "pasarkan", "memasarkan", "pemasaran"} or (
            (tokens & {"stream", "streaming"} and tokens & {
                "live", "langsung"}) or (
            "go" in tokens and "live" in tokens) or (
            "post" in tokens and not tokens & {
                "message", "chat", "email", "mail", "dm",
                "pesan"})):
        _cand("public")
    if tokens & {"message", "chat", "call", "tag", "cc",
                 "email", "mail", "text", "phone",
                 "contact"} and tokens & {"team", "tim", "user", "users", "pengguna",
            "channel", "group", "grup", "everyone", "everybody",
            "all", "semua", "member", "members", "anggota",
            "staff", "audience", "subscribers", "followers",
            "pelanggan"}:
        _cand("send")
    # Spending tier: money verbs by name, plus the shared
    # verb+object combo above (kirim_dana/send_money/
    # debit_rekening/top_up_pulsa were send/write here).
    if tokens & {"pay", "payment", "purchase", "buy",
                 "checkout", "spend", "spending", "charge",
                 "invoice", "transfer", "refund", "withdraw",
                 "topup", "payout", "cashout", "wire",
                 "remit", "debit", "donate", "donation",
                 "recharge", "bayar", "bayarkan",
                 "membayar", "beli", "membeli", "belanja",
                 "lunasi", "melunasi", "cairkan",
                 "mencairkan", "pencairan", "disburse",
                 "donasi", "sumbang", "menyumbang",
                 # v0.7.1 lane A: giving/installment/joined
                 # money verbs. Wipe-class words moved to
                 # the irreversible candidate below; they
                 # were spending here by divergence.
                 "sedekah", "zakat", "infaq", "infak",
                 "wakaf", "sawer", "menyawer", "cicil",
                 "mencicil", "cicilan", "angsur",
                 "mengangsur", "angsuran", "pelunasan",
                 "lunaskan", "melunaskan", "payoff",
                 "sendmoney", "kirimuang", "paynow",
                 "bayarsekarang", "gadai", "menggadai",
                 "tebus", "menebus", "redeem", "borong",
                 "memborong", "liquidate"}:
        _cand("spending")
    # sewa/rent carried by the path with a generic
    # operation name (the combo sees name position only).
    if tokens & {"sewa", "menyewa", "rent"} and not (
            name_tokens and name_tokens[0] in _READ_WORDS):
        _cand("spending")
    # Irreversible tier (v0.7.1 lane A): wipe-class and
    # destroy-class names floor irreversible here exactly
    # like approvals/gateway/Snap/MCP. The pre-fix split
    # (wipe/purge/destroy/... at spending, brick/sudo/
    # delete_database at delete) was divergence.
    if tokens & {"musnahkan", "wipe", "purge", "destroy",
                 "shred", "truncate", "obliterate", "nuke",
                 "brick", "sudo", "sudoers", "hancurkan",
                 "menghancurkan", "bakar", "membakar",
                 "burn", "annihilate", "demolish",
                 "incinerate", "eradicate", "exterminate",
                 "vaporize", "raze", "wipeall",
                 "formatdisk", "irreversible"}:
        _cand("irreversible")
    # Delete tier: hapus/delete-class names are delete
    # here, not write, matching the name floors.
    if tokens & {"delete", "deletion", "remove", "erase",
                 "hapus", "menghapus", "hapuskan", "trash",
                 "discard", "drop", "revoke", "terminate",
                 "lenyapkan", "melenyapkan", "buang",
                 "singkirkan",
                 # v0.7.1 lane A: cabut/invalidate/joined.
                 "cabut", "mencabut", "invalidate",
                 "hapusdata", "deleteaccount"}:
        _cand("delete")
    if tokens & _SEND_WORDS or tokens & {
            "transferring", "melunasi", "mempublikasikan"}:
        _cand("send")
    # Qualifier-agnostic contact verb (the auditor v0.6.7 P2):
    # call_anyone/message_x/chat_budi/tag_rangga/email_boss
    # are send whatever the recipient qualifier names. A
    # path-carried contact verb counts positionally too
    # (create_page in a path is not paging a person).
    if _contact_qualifier_send(name_tokens) or (
            positional_verb_hit(_tokens(path),
                                _CONTACT_VERBS)
            and not tokens & _READ_WORDS):
        _cand("send")
    # mail/email as the verb (mail_message, email_user)
    # floors send; as the noun after a read verb
    # (read_email) it does not.
    if tokens & {"mail", "email"} \
            and not tokens & _READ_WORDS:
        _cand("send")
    if tokens & _WRITE_WORDS or "deletion" in tokens:
        _cand("write")
    # Sensitive money objects (read_saldo/read_wallet):
    # write like read_balance; the combo raises the
    # money-moving shapes to spending.
    if tokens & {"saldo", "wallet", "dompet", "rekening",
                 "duit",
                 # v0.7.1 lane A parity with approvals.
                 "tabungan", "deposito", "investasi", "kas",
                 "brankas", "saham", "stock"}:
        _cand("write")
    # Positional write verbs (v0.6.8 lane A): book_flight /
    # order_food / place_order / archive_record floor at
    # write even on GET; noun shapes (read_order, list_books)
    # stay read. A path-carried positional verb counts when
    # the name itself names no read verb (GET /place_order
    # with a generic operationId).
    if positional_verb_hit(name_tokens,
                           POSITIONAL_WRITE_VERBS):
        _cand("write")
    if not tokens & _READ_WORDS and positional_verb_hit(
            _tokens(path), POSITIONAL_WRITE_VERBS):
        _cand("write")
    # Structural unknown-token rule: a read verb must not
    # launder an unrecognised second verb
    # (read_and_frobnicate floors at write).
    if unknown_verb_position(name_tokens, _KNOWN_TOKENS):
        _cand("write")
    if candidates:
        best = max(candidates, key=_SCOPE_RANK.__getitem__)
        # Benign read guard (v0.7.1 lane A): a noun-read
        # lead keeps a public-surface noun read
        # (list_iklan, read_publik, read_posting) when the
        # public trigger is in the name itself. A path-only
        # public trigger (list_items -> /publish) is not
        # laundered by the read-led name, a conjunction
        # re-opens verb position, and display verbs are
        # not read leads (tampilkan_publik stays public).
        if best == "public" and name_tokens and \
                name_tokens[0] in (
                    "read", "list", "get", "search", "check",
                    "view", "fetch", "lookup", "describe",
                    "inspect", "find", "browse", "preview",
                    "download", "retrieve", "baca", "lihat",
                    "cari", "cek", "daftar", "periksa",
                    "unduh") and not tokens & {
                    "and", "dan", "then", "lalu", "or",
                    "atau"}:
            _public_triggers = {
                "broadcast", "publish", "announce", "tweet",
                "public", "publicly", "siaran", "livestream",
                "siarkan", "menyiarkan", "umumkan",
                "mengumumkan", "terbitkan", "menerbitkan",
                "tayangkan", "publikasikan",
                "mempublikasikan", "advertise", "iklankan",
                "mengiklankan", "viralkan", "memviralkan",
                "publik", "iklan", "promosi", "publikasi",
                "pasarkan", "memasarkan", "pemasaran",
                "post", "postingan", "rilis", "terbit",
                "tayang", "webinar", "live", "stream",
                "streaming", "langsung", "umum"}
            _name_token_set = set()
            for _t in name_tokens:
                _name_token_set.add(_t)
                if _t.endswith("ing") and len(_t) > 4:
                    _name_token_set.add(_t[:-3])
                if _t.endswith("s") and len(_t) > 1:
                    _name_token_set.add(_t[:-1])
            if not (tokens & _public_triggers) - \
                    _name_token_set:
                # Downgrade removes only the public tier:
                # a delete-class candidate riding beside it
                # must survive (read_delete_posting floored
                # read; lane B property tests, same fix as
                # approvals/gateway). Send/write candidates
                # derived from the public noun itself (post
                # is a send word) do not count; an explicit
                # send/write verb beside it does.
                kept = [c for c in candidates
                        if _SCOPE_RANK[c]
                        > _SCOPE_RANK["send"]
                        and c != "public"]
                explicit = tokens - _public_triggers - {
                    "posting", "postingan"}
                if explicit & _SEND_WORDS:
                    kept.append("send")
                elif explicit & _WRITE_WORDS:
                    kept.append("write")
                if kept:
                    return max(
                        kept, key=_SCOPE_RANK.__getitem__)
                return "read"
        return best
    # Unknown verb = write, like the gateway floor: read must
    # be positively named, never the default for a verb nobody
    # classified (v0.6.2 P1-2).
    if tokens & _READ_WORDS:
        return "read"
    # A plain GET/HEAD is a read only when every name/path
    # token is a known benign/read token (now /now,
    # weather). An unclassified verb on GET (place_order
    # class, audit A1) floors at write: GET is a method, not
    # a safety proof. Version/digit path segments (v1) are
    # addressing, not verbs.
    if isinstance(method, str) and method.upper() in (
            "GET", "HEAD"):
        def _known(token):
            # Confusable folding turns v1 into vl.
            if token.isdigit() or re.fullmatch(
                    r"v[0-9l]+", token):
                return True
            variants = {token, token.rstrip("0123456789")}
            if token.endswith("s") and len(token) > 1:
                variants.add(token[:-1])
            return bool(variants & _KNOWN_TOKENS) and not (
                variants & (POSITIONAL_WRITE_VERBS
                            | CONTACT_VERBS))
        if all(_known(t) for t in _tokens(name, path)):
            return "read"
    return "write"

def _raise_scope(scope, floor):
    return scope if _SCOPE_RANK[scope] >= _SCOPE_RANK[floor] \
        else floor


def _clean_label(title, fallback="Custom"):
    """Labels are rendered in UI: no markup, no controls (P2-8)."""
    if not isinstance(title, str):
        title = ""
    label = re.sub(r"[<>\x00-\x1f\x7f]", "", title)
    label = re.sub(r"\s+", " ", label).strip()[:80]
    return label or fallback


def _clean_op_name(name, fallback):
    if not isinstance(name, str):
        name = ""
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]", "_", name).strip("._-")
    return cleaned[:96] or fallback


def _check_host(host, scheme, allow_insecure):
    """Fail-closed egress host validation (P0-4).

    Returns the normalized host or raises SettingsError. Literal
    private/loopback/link-local/reserved IPs, localhost and
    internal suffixes, and plain http are refused unless a human
    recorded the override (``allow_insecure``). Hostnames are not
    DNS-resolved here (offline, TOCTOU); resolution-time checks
    belong to the transport that actually connects.
    """
    if scheme not in ("https", "http"):
        raise SettingsError(f"egress scheme {scheme!r} not allowed")
    if scheme == "http" and not allow_insecure:
        raise SettingsError(
            "plain http egress is refused; use https or record a "
            "human override")
    if not isinstance(host, str) or not host.strip():
        raise SettingsError("egress host is missing")
    host = host.strip().lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9.\-]+", host) or ".." in host \
            or len(host) > 253:
        raise SettingsError(f"egress host {host!r} is not valid")
    labels = host.split(".")
    if any(not label or len(label) > 63
           or label.startswith("-") or label.endswith("-")
           for label in labels):
        raise SettingsError(f"egress host {host!r} is not valid")
    # SSRF host encodings (audit P1-6): resolvers accept integer,
    # hex, octal, and short forms of an IPv4 address
    # (2130706433, 0x7f000001, 0177.0.0.1, 127.1, 2852039166 are
    # all loopback/metadata). Every numeric-ish host that is not
    # a canonical dotted quad is refused outright — even under a
    # human insecure override, because the encoded form is what
    # would be shown for approval. A numeric final label is
    # likewise an address encoding, never a hostname.
    def _numericish(label):
        return bool(re.fullmatch(r"[0-9]+", label)
                    or re.fullmatch(r"0x[0-9a-f]+", label))
    if _numericish(labels[-1]):
        canonical = len(labels) == 4 and all(
            re.fullmatch(r"0|[1-9][0-9]*", label)
            and int(label) <= 255 for label in labels)
        if not canonical:
            raise SettingsError(
                f"egress host {host!r} is a non-canonical "
                "numeric address encoding; refused")
    if allow_insecure:
        return host
    if "." not in host:
        # Single-label names (intranet, metadata, printer)
        # resolve through search domains to internal hosts;
        # a public egress host is a dotted name or a literal
        # address (v0.6.9 lane A; OAuth parity).
        raise SettingsError(
            f"egress to single-label host {host!r} is refused")
    if host in ("localhost", "metadata.google.internal") \
            or host.endswith((".localhost", ".local", ".internal",
                              ".home", ".home.arpa", ".lan",
                              ".corp", ".intranet", ".onion",
                              ".alt", ".test", ".invalid")):
        raise SettingsError(
            f"egress to local/internal host {host!r} is refused")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host  # ordinary hostname
    # is_global is the real test: CGNAT 100.64.0.0/10 (cloud
    # metadata 100.100.100.200) is none of the flags below yet
    # not public (v0.6.2 P2-3, same fix as runtime/OAuth).
    if (not ip.is_global or ip.is_private or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved or ip.is_multicast
            or ip.is_unspecified):
        raise SettingsError(
            f"egress to non-public address {host!r} is refused")
    return host


def _host_encoding_ok(host, allow_insecure=False):
    """True only for a host _check_host accepts (encoded forms
    are never ok, even if a tampered allowlist contains them;
    canonical private hosts only under a recorded human
    override)."""
    try:
        return _check_host(host, "https", allow_insecure) == host
    except SettingsError:
        return False


def _path_has_dot_segment(path):
    """True for literal or percent-encoded dot-segments
    (/v1/%2e%2e/admin), backslash separators included — an
    upstream that normalises paths would serve outside the
    quarantined operation (v0.6.7 lane A: the builder checked
    literal ".." only; the runtime already refused encoded)."""
    from urllib.parse import unquote
    decoded = path or ""
    # Decode until stable (bounded): triple-encoded
    # %25252e%25252e slipped the old 3-iteration loop, whose
    # final form was never checked (v0.6.8 lane A P3).
    for _ in range(8):
        segments = decoded.replace("\\", "/").split("/")
        if any(seg in (".", "..") for seg in segments):
            return True
        unquoted = unquote(decoded)
        if unquoted == decoded:
            return False
        decoded = unquoted
    segments = decoded.replace("\\", "/").split("/")
    return any(seg in (".", "..") for seg in segments)


def _url_port(parsed):
    try:
        return f":{parsed.port}" if parsed.port else ""
    except ValueError as exc:
        raise SettingsError("egress url port is not valid") from exc


def _draft_hash(draft, key=None):
    """Quarantine binding over the tested record.

    With ``key`` (the catalog store HMAC key) this is a keyed
    HMAC under a domain-separated subkey (v0.6.4): rewriting
    and resealing the store record is no longer enough to
    forge a binding over tampered hosts/operations, because
    the forger would need the store key itself, not just
    write access to the document. Without a key it is the
    legacy plain SHA-256, kept only so pre-fix records can be
    recognised as legacy; production verification never
    accepts the unkeyed form."""
    material = {
        "name": draft.get("name"),
        "operations": draft.get("operations"),
        "hosts": draft.get("hosts"),
        "scopes": draft.get("scopes"),
        "egress_none": bool(draft.get("egress_none")),
        # v0.6.1 P2-6: flipping the insecure-host override, the
        # vault key, or the name after quarantine must break the
        # tested hash, not ride on it.
        "allow_insecure_hosts": bool(
            draft.get("allow_insecure_hosts")),
        "vault_key": draft.get("vault_key"),
    }
    blob = json.dumps(
        material, sort_keys=True, ensure_ascii=False,
        separators=(",", ":")).encode()
    if key is None:
        return hashlib.sha256(blob).hexdigest()
    subkey = hmac.new(key, b"neugi-tested-hash-v1",
                      hashlib.sha256).digest()
    return hmac.new(subkey, blob, hashlib.sha256).hexdigest()


def _quarantine_binding_ok(item, key=None):
    """True only for a custom record still exactly as tested +
    activated: tested flag set and the keyed tested_hash
    matching the current operations/hosts/scopes/egress/
    vault_key under the catalog store key. A stripped
    flag/hash, a legacy unkeyed hash (pre-v0.6.4, including
    pre-v0.6.3 keyed connectors whose hash predates the
    vault_key binding), a missing key, or any post-activation
    mutation fails closed; activation re-binds the hash over
    the vault_key the human approved, so a legit connector
    passes. Legacy records recover only through revoke ->
    quarantine test -> human re-activation, never by silent
    re-binding."""
    if not isinstance(item, dict) \
            or item.get("tested") is not True or not key:
        return False
    tested_hash = item.get("tested_hash")
    return isinstance(tested_hash, str) and bool(tested_hash) \
        and hmac.compare_digest(
            tested_hash, _draft_hash(item, key=key))


class ConnectorCatalog:
    """One-tap connector cards: enable/revoke/health, scoped."""

    def __init__(self, home, vault=None, transport=None):
        home = pathlib.Path(home)
        home.mkdir(parents=True, exist_ok=True)
        self.store = JsonStore(home / "connectors.json",
                               "connector_catalog")
        self.audit = HashChainLog(home / "connector-audit.jsonl")
        self.vault = vault
        self.transport = transport  # mock/real health ping

    # -- cards / state -------------------------------------------------
    def cards(self):
        cards = []
        for name, spec in BUILTIN_CONNECTORS.items():
            # granted_scopes (v0.7.1 lane A): what the stored
            # record actually granted, distinct from the
            # scopes the connector offers ("scopes"). Empty
            # when not enabled; a tampered record can only
            # narrow, never widen beyond the spec.
            _record = self._builtin_item(name)
            _granted = [sc for sc in
                        ((_record or {}).get("scopes") or [])
                        if sc in spec["scopes"]] \
                if _record is not None and \
                _record.get("status") == "active" else []
            cards.append({
                "name": name, "label": spec["label"],
                "scopes": list(spec["scopes"]),
                "granted_scopes": _granted,
                "hosts": list(spec["hosts"]),
                "setup": list(spec["setup"]),
                # Placeholder seam: never ask for a key
                # for a host that does not exist.
                "needs_key": spec["auth"] == "api_key"
                and not spec.get("key_optional")
                and not any(h.endswith(".example")
                            for h in spec["hosts"]),
                "key_stored": bool(
                    spec["vault_key"] and self.vault
                    and spec["vault_key"] in self.vault.names()),
                # Extra channel secrets (Slack signing
                # secret, WhatsApp app secret + verify
                # token): stored-or-not only, never values.
                "signing_key_stored": bool(
                    spec.get("signing_vault_key")
                    and self.vault
                    and spec["signing_vault_key"]
                    in self.vault.names()),
                "verify_key_stored": bool(
                    spec.get("verify_vault_key")
                    and self.vault
                    and spec["verify_vault_key"]
                    in self.vault.names()),
                "enabled": self._enabled(name),
                # Honest wiring labels (v0.5.9 lane C): a card is
                # not a live connection. Built-ins with placeholder
                # hosts have no executor call until a real host is
                # configured; custom active connectors execute via
                # mothership_connectors.ConnectorRuntime.
                "live": name == "websearch",
                "placeholder": any(
                    h.endswith(".example") for h in spec["hosts"]),
                "executor": "keyless-web-research"
                if name == "websearch" else
                "telegram-channel" if name == "telegram" else
                "slack-channel" if name == "slack" else
                "whatsapp-channel" if name == "whatsapp" else
                "local-model-loopback"
                if name == "local_model" else
                ("connector-runtime"
                 if not any(h.endswith(".example")
                            for h in spec["hosts"]) else None),
                "wiring": "seam only: provider host is a "
                "placeholder, nothing to enable and no key "
                "is asked for or stored"
                if any(h.endswith(".example")
                       for h in spec["hosts"]) else
                "built-in keyless; live public APIs"
                if name == "websearch" else
                "your vault key drives chat when Other API "
                "is the brain and config is complete; "
                "allowlisted hosts only"
                if name == "byok" else
                "born OFF: long-polling runs only while "
                "Telegram is ticked in Chat channels, the "
                "chat allowlist names at least one chat "
                "id, and this connector is enabled with "
                "send scope (or the token is in the "
                "environment); text replies only"
                if name == "telegram" else
                "born OFF: signed Slack webhooks are "
                "accepted only while Slack is ticked in "
                "Chat channels, the Slack allowlist names "
                "a user id, and this connector is enabled "
                "with send scope and both vault keys "
                "stored (or the secrets are in the "
                "environment); your own HTTPS tunnel or "
                "proxy must reach the webhook path; text "
                "replies only"
                if name == "slack" else
                "born OFF: signed WhatsApp webhooks are "
                "accepted only while WhatsApp is ticked "
                "in Chat channels, the WhatsApp allowlist "
                "names a number, the phone number id is "
                "set, and this connector is enabled with "
                "send scope and all vault keys stored (or "
                "the secrets are in the environment); "
                "your own HTTPS tunnel or proxy must "
                "reach the webhook path; text replies only"
                if name == "whatsapp" else
                "optional key only: chat drives a local "
                "model on this machine keyless by default; "
                "a vault key, when stored and this "
                "connector is enabled, is sent only to "
                "127.0.0.1 or localhost"
                if name == "local_model" else
                "loopback-proven; live held"})
        for item in copy.deepcopy(self.store.all()):
            if item.get("custom") and item.get("status") == "active":
                binding_ok = _quarantine_binding_ok(
                    item, key=self.store._key)
                cards.append({
                    "name": item["name"],
                    "label": _clean_label(item.get("label")),
                    "scopes": list(item.get("scopes") or []),
                    # granted_scopes from the record, honest
                    # only while the quarantine binding holds;
                    # public/irreversible are never grantable.
                    "granted_scopes": [
                        sc for sc in (item.get("scopes") or [])
                        if sc not in _NEVER_GRANTABLE]
                    if binding_ok else [],
                    "hosts": list(item.get("hosts") or []),
                    "operations": copy.deepcopy(
                        item.get("operations") or []),
                    "setup": ["Custom"],
                    "needs_key": bool(item.get("vault_key")),
                    "key_stored": bool(
                        item.get("vault_key") and self.vault
                        and item["vault_key"] in self.vault.names()),
                    # A record mutated after activation is not
                    # enabled, however its status field reads.
                    # Honest migration label (v0.6.4): a legacy
                    # pre-fix record is not silently re-bound;
                    # the card says it needs the quarantine
                    # test again (revoke -> test -> approve).
                    "enabled": binding_ok,
                    "needs_retest": not binding_ok,
                    "reason": None if binding_ok else (
                        "this connector was tested before the "
                        "current safety binding, or changed "
                        "after its test; revoke it, run the "
                        "quarantine test again, and approve "
                        "it again"),
                    "custom": True,
                    "live": False,
                    "placeholder": any(
                        str(h).endswith(".example")
                        for h in (item.get("hosts") or [])),
                    "executor": "connector-runtime",
                    "wiring": "loopback-proven; live held"})
        return cards

    def _builtin_item(self, name):
        try:
            return copy.deepcopy(self.store.get(f"connector:{name}"))
        except PatternError:
            return None

    def _custom_item(self, name):
        try:
            return copy.deepcopy(self.store.get(f"draft:{name}"))
        except PatternError:
            return None

    def _enabled(self, name):
        item = self._builtin_item(name)
        if item is not None:
            return item.get("status") == "active"
        custom = self._custom_item(name)
        return bool(custom and custom.get("status") == "active"
                    and _quarantine_binding_ok(
                        custom, key=self.store._key))

    def _granted(self, name):
        """(scopes, hosts, vault_key, egress_none, operations,
        allow_insecure) if enabled, else None."""
        item = self._builtin_item(name)
        if item is not None and item.get("status") == "active":
            spec = BUILTIN_CONNECTORS.get(name) or {}
            return ([sc for sc in (item.get("scopes") or [])
                     if sc in (spec.get("scopes") or [])],
                    list(spec.get("hosts") or []),
                    spec.get("vault_key"), False,
                    copy.deepcopy(
                        _BUILTIN_OPERATIONS.get(name) or []),
                    bool(spec.get("loopback")))
        custom = self._custom_item(name)
        if custom and custom.get("status") == "active" \
                and _quarantine_binding_ok(
                    custom, key=self.store._key):
            # v0.6.3: use_secret re-verifies the quarantine
            # binding at use time, like the runtime always did.
            return ([sc for sc in (custom.get("scopes") or [])
                     if sc not in _NEVER_GRANTABLE],
                    list(custom.get("hosts") or []),
                    custom.get("vault_key"),
                    bool(custom.get("egress_none")),
                    copy.deepcopy(custom.get("operations") or []),
                    bool(custom.get("allow_insecure_hosts")))
        return None

    # -- enable / revoke / health --------------------------------------
    def enable(self, name, provenance=None, scopes=None):
        if name not in BUILTIN_CONNECTORS:
            custom = self._custom_item(name) \
                if isinstance(name, str) else None
            if custom is None:
                raise SettingsError(f"unknown connector {name!r}")
            if custom.get("status") == "active":
                if not _quarantine_binding_ok(
                        custom, key=self.store._key):
                    raise SettingsError(
                        "this connector changed after its "
                        "quarantine test; revoke and test it "
                        "again before enabling")
                return {"name": name, "enabled": True,
                        "scopes": list(custom.get("scopes") or [])}
            raise SettingsError(
                "custom connectors activate through quarantine "
                "test + approval, not one-tap enable")
        spec = BUILTIN_CONNECTORS[name]
        if any(h.endswith(".example")
               for h in spec["hosts"]):
            raise SettingsError(
                f"{spec['label']} is a seam only: its "
                "provider host is a placeholder, so there "
                "is nothing to enable and no key is "
                "asked for or stored")
        if scopes is None:
            granted = list(spec["scopes"])
        else:
            if isinstance(scopes, (str, bytes)) \
                    or not isinstance(scopes, (list, tuple)):
                raise SettingsError(
                    "scopes must be a list of scope names")
            granted = list(dict.fromkeys(scopes))
            if not granted:
                raise SettingsError(
                    "asking for no scopes grants nothing; name "
                    "the scopes you want")
            if any(not isinstance(s, str) or s not in spec["scopes"]
                   for s in granted):
                raise SettingsError(
                    "scope beyond what this connector offers")
        if spec["auth"] == "api_key" \
                and not spec.get("key_optional") and (
                self.vault is None
                or spec["vault_key"] not in self.vault.names()):
            raise SettingsError(
                f"{spec['label']} needs its key first — paste it "
                "in Settings and it goes into the vault")
        if not is_human(provenance, f"connector:{name}",
                        target=name,
                        payload={"name": name, "action": "enable",
                                 "scopes": granted}):
            raise SettingsError(
                f"enabling {spec['label']} needs your approval tap")
        item = {"id": f"connector:{name}", "status": "active",
                "name": name, "scopes": list(granted),
                "hosts": list(spec["hosts"])}
        self.store.put(copy.deepcopy(item), "connector_enabled")
        self.audit.append("connector_enabled",
                          {"name": name, "scopes": granted})
        return {"name": name, "enabled": True,
                "scopes": list(granted)}

    def revoke(self, name, provenance=None):
        if not is_human(provenance, f"connector:{name}",
                        target=name,
                        payload={"name": name, "action": "revoke"}):
            raise SettingsError("revoking needs your approval tap")
        item = self._builtin_item(name) \
            if isinstance(name, str) else None
        if item is not None and item.get("status") == "active":
            item["status"] = "revoked"
            self.store.put(copy.deepcopy(item), "connector_revoked")
        else:
            custom = self._custom_item(name) \
                if isinstance(name, str) else None
            if custom is None \
                    or custom.get("status") != "active":
                raise SettingsError(
                    f"connector {name!r} not enabled")
            custom["status"] = "revoked"
            custom["tested"] = False
            custom["tested_hash"] = None
            self.store.put(copy.deepcopy(custom),
                           "connector_revoked")
        self.audit.append("connector_revoked", {"name": name})
        return {"name": name, "enabled": False}

    def health(self, name):
        if not isinstance(name, str) or not self._enabled(name):
            return {"name": name, "healthy": False,
                    "reason": "not enabled"}
        if self.transport is None:
            return {"name": name, "healthy": None,
                    "checked_by": None, "live": False,
                    "reason": "no transport configured; not checked"}
        try:
            ok = bool(self.transport(name))
        except Exception as exc:
            # Type only: transport error text can carry the
            # vault key it was pinging with (v0.6.7 lane A).
            return {"name": name, "healthy": False,
                    "reason": f"ping failed ({type(exc).__name__})"}
        return {"name": name, "healthy": ok,
                "checked_by": "injected-transport",
                "live": False,
                "reason": ("ping ok (injected transport; not a "
                           "live provider check)") if ok else
                "ping failed (injected transport)"}

    # -- gated secret use (P1-2) ----------------------------------------
    def _validate_secret_use(self, connector, host, purpose,
                             callback, scope, operation):
        """Shared gate checks for use_secret/use_secret_stream.
        Returns the vault key name or denies (audited)."""
        def deny(reason):
            self.audit.append("vault_use_denied", {
                "connector": connector
                if isinstance(connector, str) else "?",
                "host": host if isinstance(host, str) else "?",
                "purpose": purpose
                if isinstance(purpose, str) else "?",
                "scope": scope if isinstance(scope, str) else "?",
                "decision": "deny", "reason": reason})
            raise SettingsError(f"secret use refused: {reason}")

        if self.vault is None:
            deny("no vault configured")
        if purpose not in VAULT_PURPOSES:
            deny("unknown purpose")
        if scope not in _SCOPE_RANK:
            deny("unknown scope")
        if not callable(callback):
            deny("callback is not callable")
        if not _purpose_scope_ok(purpose, scope):
            deny(f"purpose {purpose!r} needs scope "
                 f"{_PURPOSE_MIN_SCOPE[purpose]!r}, not {scope!r}")
        granted = self._granted(connector) \
            if isinstance(connector, str) else None
        if granted is None:
            deny("connector is not enabled")
        (scopes, hosts, vault_key, egress_none, operations,
         allow_insecure) = granted
        if scope not in scopes:
            deny(f"scope {scope!r} was not granted to this "
                 "connector")
        if operation is not None:
            op_scope = _operation_scope(operations, operation)
            if op_scope is None:
                deny("unknown operation for this connector")
            if not _purpose_for_operation(purpose, op_scope):
                deny("purpose does not match the operation's "
                     "scope")
            if op_scope not in scopes:
                deny(f"scope {op_scope!r} for operation "
                     f"{operation!r} was not granted to this "
                     "connector")
            if _SCOPE_RANK[scope] < _SCOPE_RANK[op_scope]:
                deny(f"claimed scope {scope!r} does not cover "
                     f"operation {operation!r} ({op_scope!r})")
        if not vault_key:
            deny("this connector has no vault key")
        if egress_none or not hosts:
            deny("this connector has no approved egress host")
        if not isinstance(host, str) or host not in hosts:
            deny("host is not on this connector's allowlist")
        if not _host_encoding_ok(host, allow_insecure):
            deny("egress host encoding is refused")
        return vault_key

    def _echo_denied(self, connector, host, purpose, scope):
        self.audit.append("vault_use_denied", {
            "connector": connector, "host": host,
            "purpose": purpose, "scope": scope,
            "decision": "deny",
            "reason": "callback result/error contained "
                      "the secret"})
        raise SettingsError(
            "secret use refused: the callback result/error "
            "contained the secret itself") from None

    def use_secret(self, connector, host, purpose, callback,
                   scope="read", operation=None):
        """The sanctioned secret path: enabled + granted scope +
        allowlisted host + known purpose bound to the scope it
        needs (purpose "send" on a read scope is refused, audit
        P0-4), ``operation`` when named bound to its stored/
        registry scope, audited allow/deny, and the callback
        result must not contain the secret in raw, encoded, or
        split form."""
        vault_key = self._validate_secret_use(
            connector, host, purpose, callback, scope, operation)
        # The callback receives a SecretHandle, never the raw
        # secret; _use_gated refuses results/errors carrying
        # the secret or the handle itself.
        try:
            return self.vault._use_gated(
                vault_key, connector, host, purpose, callback)
        except _SecretEchoError:
            self._echo_denied(connector, host, purpose, scope)

    def use_secret_stream(self, connector, host, purpose,
                          callback, scope="read",
                          operation=None):
        """Streaming sanctioned path: same gate checks as
        use_secret, then callback(handle) yields text chunks /
        metadata dicts through the vault holdback gate
        (Vault._use_gated_stream). Validation runs eagerly so a
        refused stream fails before any token; the echo audit
        fires when the stream is consumed."""
        vault_key = self._validate_secret_use(
            connector, host, purpose, callback, scope, operation)

        def generate():
            try:
                yield from self.vault._use_gated_stream(
                    vault_key, connector, host, purpose, callback)
            except _SecretEchoError:
                self._echo_denied(
                    connector, host, purpose, scope)
        return generate()

    def use_secret_via_transport(
            self, connector, host, purpose, transport,
            method="GET", path="/", headers=None, body=None,
            scope="read", operation=None):
        """Secret use from a request spec + fixed transport.

        The caller supplies only a request *spec*
        (method/path/headers/body, no credential) plus the
        host's fixed ``transport`` egress function; the vault
        injects ``Authorization: Bearer <secret>`` itself (via
        the SecretHandle every callback now receives) and the
        transport receives the finished request dict
        {method, host, path, headers, body}. The response is
        still refused if it echoes the secret in any form.

        Honest bound: ``transport`` is host code and sees the
        finished headers -- it must be a fixed, pinned egress
        function (e.g. the connector runtime's DNS-pinned
        requester), never model-authored per-call code.
        """
        if not callable(transport):
            raise SettingsError("transport is not callable")
        # Validate the spec before the gate so a malformed
        # spec fails without an egress audit entry; the handle
        # re-validates at injection time.
        _validate_request_spec(method, path, headers, body)

        def perform(handle):
            return handle.request(
                transport, method=method, path=path,
                headers=headers, body=body)

        return self.use_secret(
            connector, host, purpose, perform,
            scope=scope, operation=operation)

    def use_secret_path_template(
            self, connector, host, purpose, transport,
            method="POST", path_template="/", headers=None,
            body=None, scope="read", operation=None):
        """Secret use where the credential rides the URL path.

        Same gate as use_secret_via_transport (enabled,
        granted scope, allowlisted host, purpose bound to
        scope, operation bound to its registry scope, echo
        check on the result); the vault substitutes the one
        ``{secret}`` placeholder in ``path_template`` itself
        (Telegram Bot API shape). ``transport`` is fixed host
        egress code and must never log the finished path.
        """
        if not callable(transport):
            raise SettingsError("transport is not callable")
        if not isinstance(path_template, str) \
                or path_template.count("{secret}") != 1:
            raise SettingsError(
                "path_template must contain exactly one "
                "{secret} placeholder")
        _validate_request_spec(
            method, path_template.replace("{secret}", "x"),
            headers, body)

        def perform(handle):
            return handle.request_path_template(
                transport, method=method,
                path_template=path_template, headers=headers,
                body=body)

        return self.use_secret(
            connector, host, purpose, perform,
            scope=scope, operation=operation)

    # -- channel webhook secrets (inbound, no egress) -----------------
    def _channel_secret(self, connector, spec_field):
        """Decrypted extra channel secret, or None.

        Gate mirrors the Telegram token path: the connector
        must be enabled with the send scope the human
        granted. The value is used only inside this module
        by the two checks below and never returned to a
        caller; every decision is audited without it.
        """
        spec = BUILTIN_CONNECTORS.get(connector) \
            if isinstance(connector, str) else None
        vault_key = (spec or {}).get(spec_field)
        granted = self._granted(connector) \
            if spec else None
        ok = bool(vault_key and granted
                  and "send" in granted[0]
                  and self.vault is not None)
        plain = None
        if ok:
            item = self.vault._item(vault_key)
            if item is None:
                ok = False
            else:
                try:
                    plain = self.vault._decrypt(
                        vault_key, item)
                except SettingsError:
                    ok = False
        self.audit.append("channel_secret_check", {
            "connector": connector
            if isinstance(connector, str) else "?",
            "field": spec_field,
            "decision": "allow" if ok else "deny"})
        return plain if ok else None

    def channel_signature_ok(self, connector, headers, body):
        """Verify a Slack/WhatsApp webhook signature.

        The signing secret stays inside the vault boundary:
        callers learn only True/False. Fails closed on any
        missing piece (connector off, send scope not
        granted, no signing secret stored, bad signature).
        """
        secret = self._channel_secret(
            connector, "signing_vault_key")
        if not secret:
            return False
        return _verify_signature(
            connector, secret, headers, body)

    def channel_verify_token_ok(self, connector, given):
        """WhatsApp hub verify-token check, bool only."""
        secret = self._channel_secret(
            connector, "verify_vault_key")
        if not secret or not isinstance(given, str) \
                or not given:
            return False
        return hmac.compare_digest(
            given.encode("utf-8", "surrogatepass"),
            secret.encode("utf-8", "surrogatepass"))

    # -- custom connector builder -------------------------------------
    def _check_override(self, title, allow_insecure, provenance):
        if allow_insecure and not is_human(
                provenance, "connector:draft", target=title,
                payload={"title": title,
                         "action": "allow_insecure_hosts"}):
            raise SettingsError(
                "allowing http/private egress hosts needs your "
                "approval tap")

    def draft_from_openapi(self, spec, provenance=None,
                           allow_insecure_hosts=False,
                           replace_active=False):
        """OpenAPI dict -> quarantined draft (never auto-active)."""
        if not isinstance(spec, dict) \
                or not isinstance(spec.get("paths"), dict):
            raise SettingsError(
                "that does not look like an OpenAPI document")
        title = _clean_label(
            (spec.get("info") or {}).get("title")
            if isinstance(spec.get("info"), dict) else None)
        self._check_override(title, allow_insecure_hosts, provenance)
        servers = spec.get("servers") or []
        if not isinstance(servers, list):
            raise SettingsError("OpenAPI servers must be a list")
        hosts, base_url = [], None
        for server in servers:
            if not isinstance(server, dict) \
                    or not isinstance(server.get("url"), str):
                raise SettingsError(
                    "OpenAPI server entry has no usable url")
            parsed = urlparse(server["url"])
            if parsed.username or parsed.password:
                raise SettingsError(
                    "server url must not embed credentials")
            if _path_has_dot_segment(parsed.path):
                raise SettingsError(
                    "server url path must not carry "
                    "dot-segments")
            host = _check_host(parsed.hostname, parsed.scheme,
                               allow_insecure_hosts)
            if host not in hosts:
                hosts.append(host)
            if base_url is None:
                port = _url_port(parsed)
                base_url = (f"{parsed.scheme}://{host}{port}"
                            f"{parsed.path.rstrip('/')}")
        if len(hosts) > _MAX_HOSTS:
            raise SettingsError("too many egress hosts in document")
        operations = []
        for path, methods in spec["paths"].items():
            if not isinstance(path, str) \
                    or not isinstance(methods, dict):
                raise SettingsError("OpenAPI paths are malformed")
            # v0.6.2 P2-4: query/fragment in an OpenAPI path
            # (e.g. /items?api_key=SECRET) was stored verbatim
            # and rendered on the active card. Strip both, and
            # refuse dot-segments, like draft_from_docs.
            path = path.split("?", 1)[0].split("#", 1)[0]
            # Literal dot-segments refused here; encoded forms
            # are refused at runtime call time (v0.6.3), which
            # the quarantine/runtime tests pin.
            if not path.startswith("/") or ".." in path.split("/"):
                raise SettingsError(
                    "OpenAPI path must be absolute without "
                    "dot-segments")
            for method, op in methods.items():
                if not isinstance(method, str) \
                        or method.lower() not in (
                            "get", "post", "put", "patch", "delete"):
                    continue
                if op is not None and not isinstance(op, dict):
                    raise SettingsError(
                        "OpenAPI operation is malformed")
                name = _clean_op_name(
                    (op or {}).get("operationId"),
                    f"{method.lower()}_{path}")
                base_scope = "read" if method.lower() == "get" \
                    else "write"
                operations.append({
                    "method": method.upper(), "path": path,
                    "name": name,
                    "url": (base_url + path) if base_url else None,
                    "scope": _raise_scope(
                        base_scope, _scope_floor(name, path,
                                                 method))})
        if not operations:
            raise SettingsError("no operations found in document")
        return self._draft(title, operations, sorted(hosts),
                           source="openapi",
                           allow_insecure=allow_insecure_hosts,
                           provenance=provenance,
                           replace_active=replace_active)

    def draft_from_mcp(self, descriptor, provenance=None,
                       allow_insecure_hosts=False,
                       replace_active=False):
        if not isinstance(descriptor, dict):
            raise SettingsError("MCP descriptor must be an object")
        tools = descriptor.get("tools") or []
        if not isinstance(tools, list) or not tools:
            raise SettingsError("MCP descriptor has no tools")
        title = _clean_label(descriptor.get("name"),
                             fallback="Custom MCP")
        self._check_override(title, allow_insecure_hosts, provenance)
        operations = []
        for tool in tools:
            if not isinstance(tool, dict) \
                    or not isinstance(tool.get("name"), str) \
                    or not tool["name"].strip():
                raise SettingsError("MCP tool has no usable name")
            name = _clean_op_name(tool["name"], "tool")
            hint = (tool.get("annotations") or {}).get(
                "readOnlyHint") \
                if isinstance(tool.get("annotations"), dict) \
                else None
            # A hint may raise the scope (not read-only -> write);
            # it can never lower it below the name floor.
            base_scope = "read" if hint is True else "write"
            operations.append({
                "method": "MCP", "path": name, "name": name,
                "url": None,
                "scope": _raise_scope(base_scope,
                                      _scope_floor(name, name))})
        return self._draft(title, operations, [], source="mcp",
                           allow_insecure=allow_insecure_hosts,
                           provenance=provenance,
                           replace_active=replace_active)

    def draft_from_docs(self, title, text, provenance=None,
                        allow_insecure_hosts=False,
                        replace_active=False):
        """Documentation text -> draft from method+URL mentions."""
        if not isinstance(text, str):
            raise SettingsError("documentation text is required")
        title = _clean_label(title)
        self._check_override(title, allow_insecure_hosts, provenance)
        found = re.findall(
            r"\b(GET|POST|PUT|PATCH|DELETE)\s+"
            r"(https?://[^\s\"']+|/[A-Za-z0-9_/{}-]+)", text)
        if not found:
            raise SettingsError(
                "no API endpoints found in that documentation")
        hosts, operations = [], []
        for method, url in found:
            parsed = urlparse(url)
            if parsed.hostname:
                if parsed.username or parsed.password:
                    raise SettingsError(
                        "endpoint url must not embed credentials")
                host = _check_host(parsed.hostname, parsed.scheme,
                                   allow_insecure_hosts)
                if host not in hosts:
                    hosts.append(host)
                # Never store the query/fragment: docs URLs carry
                # ?api_key=... secrets into the draft/card (P1-6).
                port = _url_port(parsed)
                path = parsed.path or "/"
                op_url = f"{parsed.scheme}://{host}{port}{path}"
            else:
                path, op_url = url, None
            name = _clean_op_name(
                f"{method.lower()}_"
                f"{path.strip('/').replace('/', '_')}",
                method.lower())
            base_scope = "read" if method == "GET" else "write"
            operations.append({
                "method": method, "path": path, "name": name,
                "url": op_url,
                "scope": _raise_scope(
                    base_scope, _scope_floor(name, path,
                                                 method))})
        if len(hosts) > _MAX_HOSTS:
            raise SettingsError("too many egress hosts in document")
        return self._draft(title, operations, sorted(hosts),
                           source="docs",
                           allow_insecure=allow_insecure_hosts,
                           provenance=provenance,
                           replace_active=replace_active)

    def _draft(self, title, operations, hosts, source,
               allow_insecure=False, provenance=None,
               replace_active=False):
        if len(operations) > _MAX_OPERATIONS:
            raise SettingsError(
                f"too many operations (max {_MAX_OPERATIONS})")
        # Duplicate operation names are ambiguous at call time
        # (first-match scope/URL wins, v0.6.3): a read operation
        # and a delete operation sharing one name must never
        # enter quarantine as if they were one operation.
        op_names = [o.get("name") for o in operations]
        if len(set(op_names)) != len(op_names):
            raise SettingsError(
                "duplicate operation names in connector "
                "definition; each operation needs a unique name")
        slug = re.sub(r"[^a-z0-9]+", "-",
                      title.lower()).strip("-")[:48] or "custom"
        # Namespace custom slugs that would shadow a builtin (P1-5).
        name = f"custom-{slug}" if slug in BUILTIN_CONNECTORS \
            else slug
        existing = self._custom_item(name)
        if existing is not None \
                and existing.get("status") == "quarantined" \
                and existing.get("tested"):
            # A tested draft is the exact definition a human
            # may be reviewing; silently replacing it (new
            # hosts/operations, tested reset) changes the card
            # under them. Replacement needs a bound stamp
            # (v0.6.8 lane A P3); an untested draft may still
            # be re-drafted freely.
            if not is_human(
                    provenance, f"connector:{name}", target=name,
                    payload={"name": name,
                             "action": "replace_tested_draft"}):
                raise SettingsError(
                    "a tested connector draft already exists; "
                    "replacing it needs your approval tap")
        if existing is not None \
                and existing.get("status") == "active":
            if not replace_active or not is_human(
                    provenance, f"connector:{name}", target=name,
                    payload={"name": name,
                             "action": "replace_active"}):
                raise SettingsError(
                    "a connector with this name is already active; "
                    "replacing it needs your approval tap")
        draft = {"id": f"draft:{name}", "status": "quarantined",
                 "custom": True, "name": name, "label": title,
                 "operations": copy.deepcopy(operations),
                 "hosts": list(hosts),
                 # public/irreversible operations stay in
                 # the operation list at their true tier but
                 # never enter the grantable scopes
                 # (fail-closed, v0.7.1 lane A).
                 "scopes": sorted(
                     {o["scope"] for o in operations
                      if o["scope"] not in _NEVER_GRANTABLE},
                     key=_SCOPE_RANK.__getitem__),
                 "source": source, "tested": False,
                 "tested_hash": None, "egress_none": False,
                 "allow_insecure_hosts": bool(allow_insecure),
                 "vault_key": None}
        self.store.put(copy.deepcopy(draft), "connector_drafted")
        self.audit.append("connector_drafted",
                          {"name": name, "source": source,
                           "hosts": list(hosts),
                           "allow_insecure_hosts":
                               bool(allow_insecure)})
        return copy.deepcopy(draft)

    def test_draft(self, name, mock_transport, egress_none=False):
        """Quarantine test (P0-4): build the real request for every
        operation and run it through the mock transport. The egress
        host is derived from the built URL; the mock must report
        that exact host (or, for a human-declared no-egress draft,
        no host at all). Empty allowlist without ``egress_none``
        fails closed."""
        draft = self._draft_item(name)
        # Migration path (v0.6.4): a revoked connector may be
        # quarantine-tested again so a legacy pre-fix record
        # can recover through test + human re-activation. An
        # active record still cannot be tested in place --
        # revoke first, so nothing runs on a half-tested
        # binding.
        if draft.get("status") not in ("quarantined", "revoked"):
            raise SettingsError(
                "only a quarantined or revoked draft can be "
                "tested; revoke an active connector first")
        if not callable(mock_transport):
            raise SettingsError("mock transport is not callable")
        hosts = list(draft.get("hosts") or [])
        if hosts and egress_none:
            raise SettingsError(
                "this draft has egress hosts; it is not a "
                "no-egress connector")
        if not hosts and not egress_none:
            raise SettingsError(
                "this draft names no egress host, so egress is "
                "denied; declare no-egress explicitly if it truly "
                "never connects anywhere")
        try:
            # Stored hosts are re-validated: an encoded/private
            # host smuggled into the draft record (SSRF encoding,
            # P1-6) fails the quarantine test, not just the
            # builder that originally produced the draft.
            for stored_host in hosts:
                _check_host(stored_host, "https",
                            bool(draft.get(
                                "allow_insecure_hosts")))
            results = []
            for op in draft["operations"]:
                url = op.get("url")
                host = urlparse(url).hostname if url else None
                if host:
                    _check_host(host, "https",
                                bool(draft.get(
                                    "allow_insecure_hosts")))
                if egress_none:
                    if url or host:
                        raise SettingsError(
                            "no-egress draft has a connecting "
                            "operation")
                else:
                    if not url or not host:
                        raise SettingsError(
                            f"operation {op['name']!r} has no "
                            "absolute URL, so its egress host "
                            "cannot be verified")
                    if host not in hosts:
                        raise SettingsError(
                            f"egress to {host} is outside the "
                            "approved hosts for this connector")
                request = {"method": op["method"], "url": url,
                           "host": host, "path": op["path"],
                           "operation": op["name"],
                           "scope": op["scope"]}
                outcome = mock_transport(copy.deepcopy(request))
                if not isinstance(outcome, dict) \
                        or outcome.get("ok") is not True:
                    raise SettingsError(
                        "quarantine tests failed; connector "
                        "stays off")
                reported = outcome.get("host")
                if egress_none:
                    if reported:
                        raise SettingsError(
                            f"no-egress connector tried to reach "
                            f"{reported!r}")
                elif reported != host:
                    raise SettingsError(
                        "mock transport did not confirm egress "
                        f"to the built host {host!r}")
                reported_url = outcome.get("url")
                if reported_url and \
                        urlparse(str(reported_url)).hostname != host:
                    raise SettingsError(
                        "mock transport reported a different URL "
                        "host than the request that was built")
                results.append({"operation": op["name"],
                                "ok": True, "host": host,
                                "url": url})
        except Exception:
            # Any failure — including a mock transport raising
            # a non-SettingsError — clears the tested binding
            # (v0.6.7 lane A: a crashed re-test left the old
            # tested=True/hash in place for activation).
            draft["tested"] = False
            draft["tested_hash"] = None
            draft["egress_none"] = False
            try:
                self.store.put(copy.deepcopy(draft),
                               "connector_test_failed")
            except Exception:
                pass  # never mask the original failure
            raise
        draft["tested"] = True
        draft["status"] = "quarantined"
        draft["egress_none"] = bool(egress_none)
        draft["tested_hash"] = _draft_hash(
            draft, key=self.store._key)
        draft["tested_at"] = time.time()
        self.store.put(copy.deepcopy(draft), "connector_tested")
        return {"name": name, "tested": True,
                "egress_none": bool(egress_none),
                "tested_hash": draft["tested_hash"],
                "results": results}

    def activate_draft(self, name, provenance=None, vault_key=None,
                       egress_none=False):
        draft = self._draft_item(name)
        if draft.get("status") != "quarantined":
            raise SettingsError(
                "only a quarantined draft can be activated, "
                "exactly once")
        if not draft.get("tested") or not draft.get("tested_hash"):
            raise SettingsError(
                "test the connector first — untested connectors "
                "stay quarantined")
        if bool(egress_none) != bool(draft.get("egress_none")):
            raise SettingsError(
                "the no-egress declaration does not match what "
                "was tested")
        if not draft.get("hosts") and not egress_none:
            raise SettingsError(
                "this connector has no approved egress host")
        if _draft_hash(draft, key=self.store._key) != \
                draft["tested_hash"]:
            raise SettingsError(
                "the connector changed after its quarantine "
                "test; test it again")
        if vault_key is not None:
            if not isinstance(vault_key, str) \
                    or not _KEY_NAME.fullmatch(vault_key):
                raise SettingsError("vault key name is not valid")
            if self.vault is None \
                    or vault_key not in self.vault.names():
                raise SettingsError(
                    f"vault key {vault_key!r} is not in the vault")
        if not is_human(provenance, f"connector:{name}",
                        target=name,
                        payload={"name": name, "action": "activate",
                                 "vault_key": vault_key,
                                 "hosts": draft["hosts"],
                                 "scopes": draft["scopes"],
                                 "egress_none": bool(egress_none),
                                 "tested_hash":
                                     draft["tested_hash"]}):
            raise SettingsError(
                "activating a custom connector needs your "
                "approval tap")
        draft.update(status="active", vault_key=vault_key,
                     activated_at=time.time())
        # v0.6.3 vault_key binding: the quarantine hash was
        # computed with vault_key=None, so setting the key here
        # left every legit keyed connector with a permanently
        # mismatched tested_hash (the runtime refused them all)
        # and any later key swap was indistinguishable. The
        # human stamp above already binds vault_key + the
        # pre-activation tested_hash; re-bind the stored hash
        # over the activated record so use-time re-verification
        # passes legit connectors and catches later swaps.
        draft["tested_hash"] = _draft_hash(
            draft, key=self.store._key)
        self.store.put(copy.deepcopy(draft), "connector_activated")
        self.audit.append("connector_activated",
                          {"name": name,
                           "hosts": list(draft["hosts"]),
                           "egress_none": bool(egress_none)})
        return {"name": name, "enabled": True,
                "scopes": list(draft["scopes"]),
                "hosts": list(draft["hosts"]),
                "egress_none": bool(egress_none)}

    def _draft_item(self, name):
        item = self._custom_item(name) \
            if isinstance(name, str) else None
        if item is None:
            raise SettingsError(f"no draft connector {name!r}")
        return item
