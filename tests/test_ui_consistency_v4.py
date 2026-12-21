"""Auditor v3 UI/UX + connect residual fixes."""
import pathlib, re, unittest
ROOT=pathlib.Path(__file__).resolve().parent.parent
def read(p): return (ROOT/p).read_text(encoding='utf-8')
class UiConsistencyV4(unittest.TestCase):
    def test_body_font_one_owner(self):
        self.assertNotIn('font-family: system-ui', read('ui/styles.css'))
        self.assertIn('body{font-family:var(--font-body)}', read('ui/theme.css'))
        self.assertNotIn('system-ui', read('ui/app.html'))
    def test_form_controls_inherit_brand_font(self):
        self.assertIn('select,input,textarea,button{font-family:inherit', read('ui/theme.css'))
        self.assertIn('#theme-picker{font-family:var(--font-body)}', read('ui/theme.css'))
    def test_rail_toggle_radius_symmetric(self):
        self.assertNotIn('border-radius:9px 9px 0 0', read('ui/theme.css'))
        self.assertNotIn('border-radius:var(--ctl-radius) var(--ctl-radius) 0 0', read('ui/app-shell.css'))
    def test_hex_residual_only_meta_theme_color(self):
        for name in ['ui/workspace.html','ui/editor.html','ui/app.html','ui/inspector.html','ui/styles.css']:
            vals=re.findall(r'#[0-9a-fA-F]{3,8}\b', read(name))
            self.assertTrue(all(v.lower()=='#f97002' for v in vals), (name,vals))
    def test_tab_strip_browser_like(self):
        css=read('ui/app-shell.css'); js=read('ui/mothership-app.js')
        self.assertIn('border-radius:7px 7px 0 0',css)
        self.assertIn('.project-tab.active{background:var(--bg)',css)
        self.assertIn('project-tabs-add',js)
        self.assertIn('prev.hidden=!overflow',js)
        self.assertIn('strip.append(prev,scroll,next,add)',js)
        self.assertIn('margin-bottom:-1px',css)
        self.assertIn('ArrowRight',js)
        self.assertNotIn('border-radius:999px;white-space:nowrap}\n.project-tab.active',css)
    def test_deep_ui_global_contract(self):
        css=read('ui/theme.css')
        self.assertIn('html,body{overflow-x:clip}',css)
        self.assertIn('select:focus-visible',css)
        self.assertIn('@media(prefers-reduced-motion:reduce)',css)
    def test_connect_retry_and_files_focus_retry(self):
        js=read('ui/mothership-app.js'); ed=read('ui/editor.html')
        self.assertIn('async function connectApi',js)
        self.assertIn('e.status===401',js)
        self.assertIn('[350,1200,2500]',js)
        self.assertIn('Tree loads async on first open',ed)
if __name__=='__main__': unittest.main()
