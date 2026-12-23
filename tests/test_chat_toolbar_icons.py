"""Chat toolbar icons (Rangga 22 Dec 2026): chatbox too
narrow under a text badge + permanent session list. Status
is one lamp, active session one sticky tab, sessions/new/
search an icon row, session list a popup; workspace bar
icons only. No text buttons in main chat/workspace chrome.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "ui/app.html").read_text(encoding="utf-8")
JS = (ROOT / "ui/mothership-app.js").read_text(encoding="utf-8")
CSS = (ROOT / "ui/app-shell.css").read_text(encoding="utf-8")


class ChatToolbarIconsTest(unittest.TestCase):
    def test_lamp_not_text_badge(self):
        self.assertIn('class="chat-lamp" id="chat-mode-badge"', HTML)
        self.assertIn("chat-lamp-dot", HTML)
        self.assertIn('id="chat-mode-text"', HTML)
        self.assertNotIn('class="demo-badge" id="chat-mode-badge"', HTML)
        self.assertNotIn("Chat live: Savant on your key</span>", HTML)
        for needle in ("function setChatBadge", 'data-state="live"',
                       "chatBadgeLive", "badge.dataset.tip=text"):
            self.assertIn(needle, JS + CSS)
        # No writer may wipe the lamp with textContent again.
        self.assertNotIn('badge.textContent=uiText(chatBadgeKey)', JS)
        self.assertNotIn('chatBadge.textContent=uiText(chatBadgeKey)', JS)

    def test_session_icon_row_popup_sticky_tab(self):
        for needle in ('id="chat-toolbar"', 'id="chat-sticky-tab"',
                       'id="chat-sticky-title"',
                       'id="chat-session-new"',
                       'id="chat-sessions-close"'):
            self.assertIn(needle, HTML)
        # Duplicate session/palette icons removed (deepening):
        # sticky tab opens sessions, header opens palette.
        self.assertNotIn('id="chat-sessions-open"', HTML)
        self.assertNotIn('id="chat-search-open"', HTML)
        # Popup starts hidden; sticky tab is the always-on call.
        self.assertIn('id="chat-sessions" role="dialog"', HTML)
        self.assertRegex(HTML, r'id="chat-sessions"[^>]*hidden')
        for needle in ("function setChatSessionsOpen",
                       "function renderChatStickyTab",
                       "chat-sticky-title"):
            self.assertIn(needle, JS)
        for needle in (".chat-toolbar{position:sticky",
                       ".chat-sessions{position:absolute",
                       ".chat-sticky-tab"):
            self.assertIn(needle, CSS)
        # New-chat and delete are icons, text sr-only.
        self.assertNotIn('data-tip="Start a fresh conversation; '
                         'this one stays saved">New chat</button>', HTML)
        self.assertIn("chat-session-delete icon-btn", JS)

    def test_workspace_bar_icons_only(self):
        self.assertIn("ide-icon-link", HTML)
        self.assertNotIn('data-i18n="expand">Expand</a>', HTML)
        self.assertNotIn('data-i18n="recorded">Recorded</a>', HTML)
        self.assertIn('class="hint sr-only" id="ide-frame-hint"', HTML)


if __name__ == "__main__":
    unittest.main()
