# Experimental features

Every experimental feature is born OFF. Turning one on in
Settings records your opt-in on this machine; it never
fabricates a provider. The Settings card shows the
effective state separately: a feature whose provider is
not present stays effectively OFF with the reason shown,
and turning the toggle off stops it immediately.
Risky actions still ask for approval whatever is on.

This page is generated from the settings registry
(`mothership_gateway/settings.py`, `SETTINGS_SCHEMA`):
the label, help and wiring text below are the same
strings the Settings cards show, exact-match gated by
tests. If this page and a card ever disagree, the card
is what the code does today and this page is the bug.

## Experimental: computer use

Setting: `experimental_computer_use` (default OFF).

Let the agent act with mouse/keyboard on the desktop outside the browser. Warning: experimental, not for production; every action needs its own exact-call approval and the kill switch stops it immediately. Browser actions stay in browser control; screen capture is not included.

Wiring today: wired behind exact-call approval: a real desktop backend is detected on this machine (xdotool on Linux/X11, ydotool subset on Linux/Wayland, cliclick on macOS; no Windows desktop backend in this build) or effective state stays OFF with the reason shown; PARTIAL, unproven on a physical desktop

How it works: `POST /api/computer-use/action` only mints an exact-call approval card (move/click/type/key/scroll, typed text shown in full on the card); approving that one card runs that one action once through the detected backend and records a hash-bound Proof receipt. There is no always-allow. `POST /api/computer-use/kill` engages the latched kill switch (pending cards burn, in-flight work stops) or re-arms it; turning the opt-in OFF also stops it immediately. Disclaimer: desktop actions run as your user on your real session through the detected tool named in Settings; the agent could act on the wrong element. No backend is proven on a physical desktop in this build.

## Experimental: voice control

Setting: `experimental_voice_control` (default OFF).

Speak to the agent and hear replies. Warning: experimental, default OFF; SWARAI Duplex Nano System, tap-to-talk half-duplex today. Listening is SWARAI ASR Nano (based on Whisper tiny by OpenAI, MIT; ggml via whisper.cpp, MIT; NeuGI did not train the ASR weights), downloaded only by the explicit command python -m mothership_app.voice_keyless download-swarai-asr-nano. Spoken replies use the browser/OS speech fallback today: the local SWARAI Nano TTS voice pack is not distributed with MotherShip and has no download command, so local TTS speaks only where that pack was installed by hand. Indonesian accuracy limited, transcript context-checked by Savant before any command, nothing auto-sent; browser speech fallback may send audio to the browser vendor.

Wiring today: wired keyless: energy-VAD gated SWARAI ASR Nano listening, barge-in/cancel, lazy load + idle unload; replies spoken by browser/OS speechSynthesis (public path today; chunked local SWARAI Nano TTS only where that pack was installed by hand, it is not distributed and has no download command). Models are not in the repo and never download silently; the only download is the explicit ASR install: python -m mothership_app.voice_keyless download-swarai-asr-nano

## Experimental: screen watch

Setting: `experimental_screen_watch` (default OFF).

Agent observes changed screen frames. Warning: experimental; screen content is sensitive, secrets are redacted before model access.

Wiring today: opt-in recorded; no screen-capture provider is bundled, so effective state stays OFF with the reason shown

## Experimental: browser control

Setting: `experimental_browser_control` (default OFF).

Agent drives a browser via DevTools (CDP). Warning: experimental; navigation/click/type still need approval per category.

Wiring today: wired: with this ON, starting the browser drawer launches a local Chromium headless over loopback CDP when no NEUGI_BROWSER_CDP_URL is configured, or attaches to that loopback CDP endpoint when it is; navigate/click/type/screenshot and human takeover run on that one session, external actions ask approval. OFF means no browser tools are offered in chat and the drawer does not start. Page-egress checking (Settings, browser egress card) is a separate opt-in that starts OFF: deny_list blocks page-initiated requests matching deny rules or resolving to private/metadata addresses (resolve-and-block, not DNS pinning), and pinned additionally launches Chromium behind a loopback CONNECT proxy that resolves each destination once and connects only to the validated address (DNS pinning, TLS naming the original host, no direct fallback if the proxy dies); pinned needs a MotherShip-launched browser (attach is refused, toggling it on while the browser runs needs a restart, local pages do not load, QUIC and non-proxied WebRTC UDP are disabled). Warning: experimental; physical Windows/macOS Chromium launch-flag behaviour is unproven.

## Experimental: memory provenance

Setting: `experimental_memory_provenance` (default OFF).

Warning: experimental, default OFF. New memories record source, version, validity and relation at write time so recall can explain where a fact came from. Off means nothing extra is stored.

Wiring today: wired: gates provenance columns on the existing MemoryFTS table and the memory explain route

## Experimental: plan annotation

Setting: `experimental_plan_annotation` (default OFF).

Warning: experimental, default OFF. Approval cards that carry a plan freeze its lines and hash so you can comment per line before approving. Off means plans are not stored on cards.

Wiring today: wired: gates plan freeze + per-line annotation on the existing approval-card record

## Related opt-in gates (not experimental toggles)

### Voice replies

Setting: `voice_replies`.

Speak chat replies aloud.

Wiring today: wired keyless, SWARAI Duplex Nano System: browser/OS speechSynthesis is the public path today (the local SWARAI Nano TTS voice pack is not distributed with MotherShip and has no download command; chunked local TTS with barge-in only on a machine where that pack was installed by hand); only while experimental voice control is ON. Models are not in the repo and never download silently

### Voice speaker

Setting: `voice_speaker`.

Which synthetic SWARAI Nano voice speaks voice replies. Anonymous synthetic voices; only used while experimental voice control and voice replies are ON and the local SWARAI Nano TTS is present (browser speechSynthesis fallback uses the browser/OS voice).

Wiring today: wired keyless, local-pack only: sent as the speaker to local SWARAI Nano TTS only where that TTS pack was installed by hand (it is not distributed with MotherShip and has no download command); no effect on the browser/OS fallback voice, which is the public path today

### Media generation (optional seam)

Setting: `media_generation`.

Placeholder seam for image / speech (TTS) / video generation: no generation provider is connected yet, so there is no Enable and no key is asked for or stored. Default off. Not required for core or input multimodal (text/image/audio/video-frame/file input). If a real provider is ever connected, generation would be spending scope, sending generated media send scope, and publishing it public scope, each asking approval for its own scope.

Wiring today: opt-in gate only, generation not wired yet: this toggle alone enables no generation and makes no call; the media_generation connector is a placeholder seam (no Enable, no key asked for or stored) until a real provider is connected, and each generation would still need approval (spending scope)

Voice note: the local SWARAI Nano TTS voice pack is
not distributed with MotherShip today and there is no
download command for it; the only voice download is the
explicit SWARAI ASR Nano install. Until a TTS pack is
installed locally by hand, the public path for spoken
replies is the browser/OS speech fallback. See
docs/USAGE.md.
