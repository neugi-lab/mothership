"""Composer contract guards (lane B, 20 Dec 2026).

Static only. Pins: real attach button (keyboard handler was on
Stop), Enter/Ctrl+Enter/Shift+Enter over an auto-grow textarea,
send/stop sharing one 38px slot with a spaceship-family send
icon (no generic arrow-up), attachment snapshot cleared only on
successful send, mic label/pressed one writer, and no native
title= on controls in app.html (iframe titles are accessible
names, not tooltips, and stay).
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(p):
    return (ROOT / p).read_text(encoding="utf-8")


class AttachButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("ui/app.html")
        cls.js = read("ui/mothership-app.js")

    def test_real_button_triggers_hidden_input(self):
        self.assertRegex(
            self.html,
            r'<button type="button"[^>]*id="composer-attach-btn"')
        self.assertRegex(
            self.html,
            r'<input id="composer-attach" type="file"[^>]*hidden')
        self.assertIn(
            '$("#composer-attach-btn").addEventListener("click"',
            self.js)
        self.assertIn('$("#composer-attach").click()', self.js)

    def test_no_fake_label_button_or_wrong_keydown(self):
        # The P0: keydown was bound to the first
        # .composer-controls .icon-btn, i.e. Stop, so keyboard
        # Stop opened the file picker. Native button activation
        # (Enter/Space -> click) replaces it entirely.
        self.assertNotIn('label[for], .composer-controls', self.js)
        self.assertNotRegex(
            self.html, r'<label[^>]*role="button"[^>]*Attach')
        stop = re.search(r'<button[^>]*id="composer-stop"[^>]*>',
                         self.html).group(0)
        self.assertIn('type="button"', stop)

    def test_short_tip_detail_in_describedby(self):
        btn = re.search(r'<button[^>]*id="composer-attach-btn"[^>]*>',
                        self.html).group(0)
        tip = re.search(r'data-tip="([^"]*)"', btn).group(1)
        self.assertLessEqual(len(tip), 90)
        self.assertIn('aria-describedby="composer-attach-hint"', btn)
        hint = re.search(
            r'id="composer-attach-hint"[^>]*>(.*?)</span>',
            self.html, re.S).group(1)
        self.assertIn("raw pixels bypass the text redactor", hint)
        self.assertIn("explicit approval", hint)


class KeyboardContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("ui/app.html")
        cls.js = read("ui/mothership-app.js")

    def test_textarea_autogrow(self):
        self.assertRegex(
            self.html, r'<textarea id="composer-text" rows="1"')
        self.assertNotRegex(
            self.html, r'<input id="composer-text"')
        self.assertIn("max-height:160px", read("ui/app-shell.css"))
        self.assertIn("Math.min(box.scrollHeight,160)", self.js)
        self.assertIn('addEventListener("input",refreshComposer)',
                      self.js)

    def test_enter_ctrl_enter_shift_enter(self):
        block = self.js.split(
            '$("#composer-text").addEventListener("keydown"')[1] \
            .split("refreshComposer();")[0]
        self.assertIn('e.key!=="Enter"', block)
        self.assertIn("e.shiftKey", block)  # newline, untouched
        self.assertIn("e.ctrlKey", block)
        self.assertIn('submitComposer((e.ctrlKey||e.metaKey)'
                      '?"build":"send")', block)
        # Ctrl+Enter builds with approval: mode forced to build,
        # selector moved visibly, approval still server-side.
        submit = self.js.split("async function submitComposer")[1] \
            .split('$("#composer").addEventListener')[0]
        self.assertIn('intent==="build"', submit)
        self.assertIn('mode="build"', submit)
        self.assertIn('modeSel.value="build"', submit)
        self.assertIn("composer-keys-hint", self.html)
        self.assertIn("Ctrl+Enter builds with approval", self.html)

    def test_one_submit_path_double_guard(self):
        self.assertEqual(
            self.js.count("async function submitComposer("), 1)
        self.assertIn(
            '$("#composer").addEventListener("submit"', self.js)
        self.assertIn('submitComposer("send")', self.js)
        submit = self.js.split("async function submitComposer")[1] \
            .split('$("#composer").addEventListener')[0]
        self.assertIn("if(chatInFlight)return false", submit)
        # streamChat is called from exactly one place.
        self.assertEqual(self.js.count("await streamChat("), 1)


class SendStopSlot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("ui/app.html")
        cls.js = read("ui/mothership-app.js")

    def test_same_slot_markup(self):
        slot = re.search(
            r'<span class="composer-send-slot"[^>]*>(.*?)</span>\s*</form>',
            self.html, re.S).group(1)
        self.assertIn('id="composer-send"', slot)
        self.assertIn('id="composer-stop"', slot)
        # Stop no longer lives in the slim controls row.
        controls = self.html.split('id="composer-controls"')[1] \
            .split("</div>")[0]
        self.assertNotIn("composer-stop", controls)
        self.assertIn(".composer-send-slot{position:relative;"
                      "width:38px;height:38px",
                      read("ui/app-shell.css"))
        # Streaming swaps the occupant, no reflow, stop not tiny.
        self.assertIn("stop.hidden=!chatInFlight", self.js)
        self.assertIn("send.hidden=chatInFlight", self.js)

    def test_send_icon_arrow_play_right(self):
        # Rangga 20 Dec: send is a right-facing arrow/play,
        # unique but in the same stroke family as the other
        # icons. Not arrow-up, not the old hull trapezoid,
        # not a copy of the Run triangle.
        self.assertNotIn("M12 19V5", self.html)
        self.assertNotIn("M3 16l4-8h10l4 8-4 3H7z", self.html)
        send = re.search(
            r'id="composer-send"[^>]*>(.*?)</button>',
            self.html, re.S).group(1)
        # Shaft + play head pointing right.
        self.assertIn("M3 12h4", send)
        self.assertIn("M8.5 4.2v15.6L20.8 12z", send)
        self.assertNotIn("M8 5v14l11-7z", send)

    def test_states_and_short_tips(self):
        send = re.search(r'<button[^>]*id="composer-send"[^>]*>',
                         self.html).group(0)
        self.assertIn('aria-disabled="true"', send)  # empty state
        self.assertIn('data-tip="Type a message first"', send)
        stop = re.search(r'<button[^>]*id="composer-stop"[^>]*>',
                         self.html).group(0)
        self.assertIn('aria-label="Stop"', stop)
        self.assertIn('data-tip="Stop"', stop)
        self.assertIn("hidden", stop)
        # Send/Stop labels follow the language switch through
        # the one I18N dict (uiText), English text unchanged.
        self.assertIn('setLabel(send,uiText("send")', self.js)
        self.assertIn('uiText("typeMessageFirst")', self.js)
        self.assertIn('setLabel(stop,uiText("stop"),uiText("stop"))',
                      self.js)

    def test_start_stop_refresh_one_family(self):
        # One run triangle, one stop square, one refresh path.
        self.assertEqual(
            self.html.count('d="M8 5v14l11-7z"'), 3)
        self.assertEqual(
            self.html.count(
                '<rect x="7" y="7" width="10" height="10" rx="1"/>'),
            2)
        refresh = re.findall(
            r'd="(M20 12a8[^"]*|M5 12a7[^"]*)"', self.html)
        self.assertTrue(refresh)
        self.assertEqual(len(set(refresh)), 1)


class AttachmentRaceAndMic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("ui/app.html")
        cls.js = read("ui/mothership-app.js")

    def test_snapshot_cleared_only_on_success(self):
        submit = self.js.split("async function submitComposer")[1] \
            .split('$("#composer").addEventListener')[0]
        self.assertIn(
            "const sentAttachments=composerAttachments.slice()",
            submit)
        # Lane D voice source rides as the 4th argument; the
        # snapshot still clears only on ok below.
        self.assertRegex(
            submit,
            r"await streamChat\(text,sentAttachments,mode,\s*"
            r"turnSource\)")
        self.assertIn("if(ok){", submit)
        self.assertIn(
            "composerAttachments=composerAttachments.filter(",
            submit)
        self.assertIn("!sentAttachments.includes(a)", submit)
        # The old unconditional wipe is gone everywhere.
        self.assertEqual(
            self.js.count("composerAttachments=[];"), 1)  # init only
        # Success means the done event landed clean.
        self.assertIn("return doneReceived&&!errorShown", self.js)
        self.assertIn("attachments:sentAttachments||[]", self.js)
        self.assertIn("else if(!input.value.trim())"
                      "input.value=text", self.js)

    def test_mic_one_writer(self):
        block = self.js.split("function setVoiceBtn(")[1] \
            .split("function insertTranscript")[0]
        self.assertIn('setAttribute("aria-pressed"', block)
        self.assertIn('setLabel(b,uiText(on?"stopVoiceNote"',
                      block)
        self.assertIn('"voiceNote"', block)
        self.assertRegex(
            self.html,
            r'id="voice-btn"[^>]*aria-pressed="false"')
        # Pill stays, proof line stays one short line.
        self.assertIn('id="voice-pill"', self.html)
        self.assertIn('proof.textContent=uiText("doneProof",'
                      '{label:event.label,', self.js)
        self.assertIn('proof.setAttribute("aria-label",full)',
                      self.js)


class DynamicLabelsNoNativeTitle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("ui/app.html")
        cls.js = read("ui/mothership-app.js")

    def test_no_title_on_controls_in_app_html(self):
        for m in re.finditer(
                r"<(button|input|select|textarea|a)\b[^>]*>",
                self.html):
            self.assertNotIn(" title=", m.group(0), m.group(0)[:80])
        # Generated controls: no title attribute/property writes
        # (meta.title is a data field, not a DOM tooltip).
        self.assertNotIn('title=\\"', self.js)
        for m in re.finditer(r"(\w+)\.title=", self.js):
            self.assertEqual(m.group(1), "meta")

    def test_setlabel_is_the_dynamic_writer(self):
        self.assertEqual(
            self.js.count("function setLabel("), 1)
        for needle in (
                'setLabel(t,collapsed?d.expandSidebar'
                ':d.collapseSidebar',
                       'setLabel(btn,chipText().fillLabel',
                       'setLabel(b,uiText(on?"stopVoiceNote"',
                       'setLabel(send,uiText("send")',
                       'setLabel(stop,uiText("stop")'):
            self.assertIn(needle, self.js)

    def test_disabled_explanations(self):
        # Settings + drawer: aria-disabled + data-tip.
        # Channel buttons are all wired now (born OFF), so
        # their tip names the missing setup instead of a
        # disabled explanation (dictionary-owned, EN+ID).
        self.assertIn(
            'enableChannelTip:"Enable {name} (allowlist + '
            'secrets still required)"', self.js)
        self.assertIn('uiText(on?"disableChannelTip"'
                      ':"enableChannelTip",{name:name})',
                      self.js)
        self.assertNotIn("transport exists", self.js)
        # Settings disabled tip is i18n-dict driven with the
        # English fallback inline (one dict owner).
        self.assertIn(
            "dict.notWired||'Not wired yet, cannot be saved'",
            self.js)
        self.assertIn(
            'notWired:"Not wired yet, cannot be saved"', self.js)
        self.assertIn('uiText("unlockTip"', self.js)
        self.assertIn(
            'unlockTip:"{why} to unlock this control"', self.js)
        self.assertIn(
            'el.getAttribute("aria-disabled")==="true"', self.js)


if __name__ == "__main__":
    unittest.main()
