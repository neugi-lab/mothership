import pathlib, unittest
ROOT=pathlib.Path(__file__).resolve().parent.parent
class SidebarAutoCollapseTest(unittest.TestCase):
    def test_auto_collapse_pin_only_persists(self):
        js=(ROOT/"ui/mothership-app.js").read_text(encoding="utf-8")
        self.assertIn("sidebarAutoCollapse",js)
        self.assertIn("sidebarTransientExpand",js)
        self.assertIn('sidebarPinned?"pinned":"auto"',js)
        self.assertIn("setSidebar(!sidebarPinned,false)",js)
        self.assertIn("350",js)
        css=(ROOT/"ui/app-shell.css").read_text(encoding="utf-8")
        self.assertIn("sidebar-pinned",css)
        self.assertIn("translateX(-6px)",css)
if __name__=="__main__": unittest.main()
