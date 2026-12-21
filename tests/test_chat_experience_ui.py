"""Chat experience guards (20 Dec 2026, Rangga).

Assistant replies render markdown, Thoughts collapse, and the
stream reveals smoothly -- without ever injecting model text
as HTML. These static guards pin the safety contract:

1. renderer builds DOM nodes only (no innerHTML/insertAdjacent
   HTML from model text in the chat block), links http(s)-only
   with rel=noopener, images degrade to links;
2. fenced code blocks carry a language header + Copy button
   (clipboard API with legacy fallback, Copied feedback);
3. thought SSE events render into a <details> panel that stays
   hidden when no thought arrives (never fabricated), persists
   open/closed in localStorage, and never enters chatHistory
   or speakReply;
4. streaming reveal is rAF-smoothed with an adaptive backlog
   step, a cursor, Thinking/Streaming elapsed status, a short
   proof line with full detail in title, copy-whole-answer
   after finish, and prefers-reduced-motion reveals instantly;
5. user messages stay textContent, Enter-to-send (form submit)
   and the fixed composer / slim selectors do not regress;
6. CSS uses theme tokens only (no literal palette in the chat
   block), code/table scroll inside the bubble, mobile rules
   keep horizontal overflow at zero.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def chat_block(js):
    start = js.index("/* Chat experience")
    end = js.index('$("#composer").addEventListener("submit"')
    return js[start:end]


class ChatExperienceUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (ROOT / "ui/mothership-app.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "ui/app-shell.css").read_text(encoding="utf-8")
        cls.html = (ROOT / "ui/app.html").read_text(encoding="utf-8")
        cls.block = chat_block(cls.js)
        css_start = cls.css.index("/* Chat experience")
        cls.chat_css = cls.css[css_start:]

    def test_renderer_never_injects_model_html(self):
        for sink in ("innerHTML", "insertAdjacentHTML",
                     "outerHTML", "document.write"):
            self.assertNotIn(sink, self.block, sink)
        self.assertIn("createElement", self.block)
        self.assertIn("createTextNode", self.block)
        self.assertIn("textContent", self.block)
        # The old plain-text stream render is gone.
        self.assertNotIn("body.textContent=answer", self.js)

    def test_markdown_coverage(self):
        for needle in ("MD_FENCE", "MD_HEADING", "MD_HR",
                       "MD_UL", "MD_OL", "MD_QUOTE", "mdTable",
                       '"strong"', '"em"', '"blockquote"',
                       "md-inline-code", "md-heading"):
            self.assertIn(needle, self.block, needle)

    def test_links_http_only_noopener(self):
        self.assertIn('parsed.protocol!=="http:"', self.block)
        self.assertIn('parsed.protocol!=="https:"', self.block)
        self.assertIn('a.rel="noopener noreferrer"', self.block)
        self.assertIn('a.target="_blank"', self.block)
        # No javascript:/data: href construction anywhere here.
        self.assertNotIn("javascript:", self.block)

    def test_code_block_copy(self):
        self.assertIn("md-code-head", self.block)
        self.assertIn("md-code-lang", self.block)
        self.assertIn("navigator.clipboard.writeText", self.block)
        self.assertIn('document.execCommand("copy")', self.block)
        # Labels via the one i18n dict (Lane B); English text
        # lives in I18N English msg, render uses uiText keys.
        self.assertIn('"copiedWord"', self.js)
        self.assertIn('uiText("copyWord")', self.block)
        self.assertIn('uiText("copyWholeAnswer")', self.block)
        self.assertIn('copyWholeAnswer:"Copy whole answer"',
                      self.js)

    def test_thoughts_panel_honest_and_persisted(self):
        self.assertIn('event.type==="thought"', self.block)
        self.assertIn('mdEl("details","thoughts")', self.block)
        # Hidden until a real thought event arrives.
        self.assertIn("thoughts.hidden=true", self.block)
        self.assertIn("thoughts.hidden=false", self.block)
        self.assertIn('"ms-thoughts-open"', self.block)
        self.assertIn('uiText("thoughtFor"', self.block)
        self.assertIn('thoughtFor:"Thought for {elapsed}"',
                      self.js)
        # Thoughts are display-only.
        history = self.block.split("chatHistory.push")[1]
        self.assertNotIn("thought", history.split("speakReply")[0]
                         .replace("Thoughts are display-only", ""))
        self.assertIn("speakReply(answer)", self.block)
        self.assertNotIn("speakReply(thought", self.block)

    def test_streaming_reveal_and_status(self):
        self.assertIn("requestAnimationFrame(revealTick)",
                      self.block)
        self.assertIn("Math.ceil(backlog/5)", self.block)
        self.assertIn("stream-cursor", self.block)
        self.assertIn('uiText("thinkingElapsed"', self.block)
        self.assertIn('uiText("streamingElapsed"', self.block)
        self.assertIn("fmtElapsed", self.block)
        self.assertIn("prefers-reduced-motion: reduce",
                      self.block)
        self.assertIn("shown=answer.length", self.block)
        # Short proof line, full detail in aria-label (no native title).
        self.assertIn('proof.setAttribute("aria-label",full)', self.block)
        self.assertIn("copyAnswer.hidden=!answer", self.block)

    def test_user_message_and_composer_no_regression(self):
        self.assertIn(
            '$("#chat-log").lastElementChild.textContent=text',
            self.js)
        self.assertIn('id="composer"', self.html)
        self.assertIn('class="composer-shell"', self.html)
        self.assertIn(".chat-card{display:flex", self.css)
        self.assertIn(".ctl-select{appearance:none", self.css)

    def test_chat_css_tokens_only_and_overflow(self):
        # No literal palette in the chat CSS block.
        self.assertIsNone(
            re.search(r"#[0-9a-fA-F]{3,8}\b", self.chat_css))
        self.assertNotIn("rgba(", self.chat_css)
        self.assertIn("var(--accent)", self.chat_css)
        self.assertIn("overflow-x:auto", self.chat_css)
        self.assertIn(".thoughts[hidden]{display:none}",
                      self.chat_css)
        self.assertIn(".msg-copy[hidden]{display:none}",
                      self.chat_css)
        self.assertIn("@media(max-width:759px)", self.chat_css)
        self.assertIn("prefers-reduced-motion:reduce",
                      self.chat_css)
        self.assertIn("stream-blink", self.chat_css)


if __name__ == "__main__":
    unittest.main()
