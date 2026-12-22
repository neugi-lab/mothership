import pathlib, re, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
class ComposerIcons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT/"ui/app.html").read_text(encoding="utf-8")
        cls.css = (ROOT/"ui/app-shell.css").read_text(encoding="utf-8")
    def test_no_wide_text_composer_buttons(self):
        for label in ("Attach","Send","Remember","Discuss",
                      "Create Wingman","Propose change","Revert"):
            self.assertNotRegex(self.html,
                r'<button[^>]*>\s*'+re.escape(label)+r'\s*</button>')
            self.assertIn(f'aria-label="{label}"', self.html) if label!="Attach" else \
                self.assertIn('aria-label="Attach text files"', self.html)
    def test_icon_buttons_have_tooltips(self):
        for tip in ("Type a message first","Save memory for recall",
                    "Discuss (executes nothing)",
                    "Create Wingman (persistent lane)"):
            self.assertIn(f'data-tip="{tip}"', self.html)
    def test_composer_clean_selectors_below(self):
        # Rangga 20 Dec: no Model/Effort/Mode labels, slim
        # invisible selectors below the composer, memory and
        # persona out of the chatbox (Settings card).
        self.assertIn('class="composer-shell"', self.html)
        self.assertLess(self.html.index('id="composer"'),
                        self.html.index('id="composer-controls"'))
        for label in ("<span>Model</span>","<span>Effort</span>",
                      "<span>Mode</span>"):
            self.assertNotIn(label, self.html)
        for aria in ('aria-label="Model"','aria-label="Effort"',
                     'aria-label="Mode"'):
            self.assertIn(aria, self.html)
        self.assertIn(".ctl-select{appearance:none", self.css)
        self.assertIn("border:0;background-color:transparent",
                      self.css)
        chat = self.html.split('id="view-chat"')[1] \
            .split('id="view-ide"')[0]
        self.assertNotIn('id="memory-form"', chat)
        self.assertNotIn('id="persona-edit"', chat)
        settings = self.html.split('id="view-settings"')[1]
        self.assertIn('id="memory-persona-card"', settings)
        self.assertIn('id="memory-form"', settings)
        self.assertIn('id="persona-edit"', settings)
        self.assertIn('class="hint sr-only" id="chat-hint"',
                      self.html)

class ReauditV096Residuals(unittest.TestCase):
    """Theme picker parity + copy drift + form icon submits."""
    @classmethod
    def setUpClass(cls):
        cls.html=(ROOT/"ui/app.html").read_text(encoding="utf-8")
        cls.theme_js=(ROOT/"ui/theme.js").read_text(encoding="utf-8")
        cls.theme_css=(ROOT/"ui/theme.css").read_text(encoding="utf-8")
        cls.css=(ROOT/"ui/app-shell.css").read_text(encoding="utf-8")
    def test_theme_picker_every_surface(self):
        # app Settings + workspace keep their own; theme.js injects
        # the compact select on every other surface.
        self.assertIn('id="theme-picker"',self.html)
        self.assertIn('id="theme-dd"',
            (ROOT/"ui/workspace.html").read_text(encoding="utf-8"))
        self.assertIn("theme-quick",self.theme_js)
        self.assertIn('picker.id = "theme-picker"',self.theme_js)
        for name in ("Hull Signal","Graphite Deck",
                     "Daylight Manifest","Beacon Contrast",
                     "Black Monogram"):
            self.assertIn(name,self.theme_js)
        self.assertIn(".theme-quick",self.theme_css)
        for page in ("editor","feed","index","inspector",
                     "memory","meter","v050"):
            self.assertIn("theme.js",
                (ROOT/f"ui/{page}.html").read_text(encoding="utf-8"),page)
    def test_copy_drift_meter_and_titles(self):
        meter=(ROOT/"ui/meter.html").read_text(encoding="utf-8")
        # Nav alignment 22 Dec 2026: Meter->Usage and
        # Measured leaps->Progress on every page, titles too.
        self.assertIn("<title>NeuGI MotherShip, Usage</title>",meter)
        self.assertIn("<h2>Usage</h2>",meter)
        v050=(ROOT/"ui/v050.html").read_text(encoding="utf-8")
        self.assertIn("<title>NeuGI MotherShip, Progress</title>",v050)
    def test_decision_form_icon_submits(self):
        for label in ("Request approval card","Save persona",
                      "Register artifact (hash-pin)",
                      "Create goal with proof","Save idea",
                      "Save feed prompt (daily)",
                      "Publish unit with citation"):
            self.assertNotRegex(self.html,
                r'<button[^>]*>\s*'+re.escape(label)+r'\s*</button>')
            self.assertIn(f'aria-label="{label}"',self.html)
        self.assertIn(".decision-form>label{display:flex",self.css)
        self.assertIn(".form-actions",self.css)

if __name__ == "__main__":
    unittest.main()

class ComposerFixedAndSwFresh(unittest.TestCase):
    """Rangga 20 Dec: composer fixed at the bottom while chat
    streams; reaudit v0.9.6: SW must not serve a stale shell."""
    @classmethod
    def setUpClass(cls):
        cls.css=(ROOT/"ui/app-shell.css").read_text(encoding="utf-8")
        cls.js=(ROOT/"ui/mothership-app.js").read_text(encoding="utf-8")
        cls.sw=(ROOT/"ui/sw.js").read_text(encoding="utf-8")
    def test_composer_fixed_log_scrolls(self):
        self.assertIn(".chat-card{display:flex;flex-direction:column",
                      self.css)
        self.assertIn("100dvh",self.css)
        self.assertIn(".chat-log{flex:1 1 auto;min-height:0",
                      self.css)
        self.assertIn("overflow-y:auto",self.css)
        self.assertIn(".composer-shell{flex:none}",self.css)
        self.assertIn("MutationObserver",self.js)
    def test_sw_update_path(self):
        self.assertIn("skipWaiting",self.sw)
        self.assertIn("clients.claim",self.sw)
        self.assertIn('cache: "reload"',self.sw)
        # Audit v0.10.21 #4: per-version update banner in
        # theme.js replaces the once-per-tab auto reload.
        self.assertIn("ms-sw-activated",self.sw)
        self.assertNotIn("ms-sw-reloaded",self.js)
        # Registration has ONE owner in theme.js (logo audit
        # 20 Dec): every surface incl. editor loads it, no
        # inline/app copies remain.
        theme=(ROOT/"ui/theme.js").read_text(encoding="utf-8")
        self.assertIn('{updateViaCache: "none"}',theme)
        self.assertIn("ms-sw-banner:",theme)
        self.assertNotIn("serviceWorker.register",self.js)
        for page in ("app","editor","feed","index","inspector",
                     "memory","meter","v050","workspace"):
            html=(ROOT/f"ui/{page}.html").read_text(encoding="utf-8")
            self.assertIn('src="theme.js"',html,page)
            self.assertNotIn("serviceWorker.register",html,page)
