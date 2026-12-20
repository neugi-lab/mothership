"""v0.10.4 UI guards: voice honesty + drawer loading.

Static needles over ui/mothership-app.js (the behaviours are
browser-side; lane C proved the backend contract and lane B
the CDP controller against real Chromium).
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")


class VoiceUiHonesty(unittest.TestCase):
    def test_server_gate_checked_before_mic(self):
        self.assertIn("status.experimental_on===false", APP_JS)
        gate = APP_JS.index("status.experimental_on===false")
        mic = APP_JS.index("openMicStreamAecFirst();", gate)
        self.assertLess(gate, mic)

    def test_permission_error_has_next_step_no_fallback(self):
        self.assertIn('err.name==="NotAllowedError"', APP_JS)
        self.assertIn("Allow the microphone in this", APP_JS)
        self.assertIn('err.name==="NotFoundError"', APP_JS)
        self.assertIn("Plug in or enable a microphone", APP_JS)

    def test_no_pack_names_install_command(self):
        self.assertIn("status.stt.install_command", APP_JS)

    def test_pill_not_listening_while_permission_pending(self):
        pill = APP_JS[APP_JS.index("function syncVoicePill"):]
        pill = pill[:pill.index("/* Browser co-pilot")]
        listening = pill[pill.index("const listening"):]
        listening = listening[:listening.index("const speaking")]
        self.assertNotIn("voiceStarting", listening)
        self.assertIn("voiceStarting", pill)

    def test_recording_discarded_after_voice_off(self):
        self.assertIn("voiceDiscardRecording=true", APP_JS)
        self.assertIn("recording discarded", APP_JS)


class DrawerLoadingHonesty(unittest.TestCase):
    def test_go_shows_loading_and_locks(self):
        # No hard-coded seconds: the navigation budget is
        # server-side (45s default, env-tunable), so a 20s
        # promise in the copy would be a lie.
        self.assertIn("slow pages can take a while", APP_JS)
        self.assertNotIn("slow pages can take up to 20s",
                         APP_JS)
        self.assertIn("go.disabled=true", APP_JS)

    def test_ready_loading_shown(self):
        self.assertIn('browserState.ready==="loading"', APP_JS)


if __name__ == "__main__":
    unittest.main()
