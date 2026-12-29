# Phone fence slice222 (experimental, PARTIAL)

Adopted 2026-12-29 as the experimental canon after Beto QC
final PASS on the byte scope. Overall status stays PARTIAL,
not stable. Public label is v0.11.1-beta.

Residuals, written plainly:
- Residual 7e: code already inside the trusted in-process
  domain is trusted; this fence does not defend against a
  compromised host process.
- Keyboard IME and physical-phone WebCrypto/IndexedDB/PWA
  are UNVERIFIED. Android evidence is Tinydroid on Hoody
  (slice220 pairing, WebCrypto, IndexedDB, fence replay
  rejected), which uses the host Chromium engine.
- Fence/relay is experimental, default OFF
  (MSHIP_EXPERIMENTAL_FENCE=1). Public relay is PARKED.
- All 61 slice222 package files are integrated here,
  including the PWA icons (PNG); package sha256
  d2e2fabb34ddde1caf9643e9cdee6b898a8e0e9896a2371827515dd4213750ee
  remains the byte pin.

Install stays the one-line v0.11.1-beta installer: idempotent,
user data never touched, rollback checkpoint kept. About >
Open release only opens the release page.
