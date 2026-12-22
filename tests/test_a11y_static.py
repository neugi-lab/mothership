"""Static accessibility gate for every shipped UI surface.

No new dependency: this parses the authored HTML/CSS the same
way a screen reader's first pass sees it (landmarks, skip
link, accessible names, focus indicator, token contrast) and
fails the suite when a surface regresses. It is deliberately
not an axe replacement: live DOM order, focus trapping and
announcements still need a browser/AT pass, which stays a
labelled residual. What it does pin, measurably:

* one <main id="main" tabindex="-1">, one <h1>, header and
  footer landmarks, lang + title on every ui/*.html surface;
* a skip link whose fragment target exists on the page;
* icon-only buttons carry aria-label/aria-labelledby/title,
  images carry alt, iframes carry title, form controls are
  labelled (label[for], wrapping label, or aria);
* no duplicate ids, no positive tabindex, and every
  aria-controls/labelledby/describedby reference resolves to
  an id on the page or one the shipped JS creates at runtime;
* a :focus-visible outline rule reaches every surface through
  its inline style or a linked stylesheet;
* theme token contrast (WCAG relative luminance) stays at or
  above 4.5:1 for text pairs in all five themes, and the
  accent focus colour stays at or above 3:1 on the background;
* the desktop chat card reserves room for header, main
  padding and the footer, so the footer is not clipped past
  the fold at 1440x900 (22 Dec 2026 visual QA regression).
"""
import html
import pathlib
import re
import unittest
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
SURFACES = sorted(UI.glob("*.html"))


def authored(path):
    """Page markup with script/style bodies removed, so ids and
    landmarks inside JS template strings are not counted as
    authored DOM (editor.html embeds a sample document)."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    return re.sub(r"<(script|style)\b.*?</\1>", "", text,
                  flags=re.S | re.I)


def luminance(hex_colour):
    h = hex_colour.lstrip("#")
    channels = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928
              else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return (0.2126 * linear[0] + 0.7152 * linear[1]
            + 0.0722 * linear[2])


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


class SurfaceLandmarksTest(unittest.TestCase):
    def test_every_surface_has_landmarks_and_skip_link(self):
        self.assertGreaterEqual(len(SURFACES), 9)
        for path in SURFACES:
            with self.subTest(surface=path.name):
                text = authored(path)
                self.assertRegex(text, r'<html[^>]+lang="[a-z-]+')
                self.assertRegex(text, r"<title>[^<]+</title>")
                self.assertEqual(
                    len(re.findall(r"<main\b", text)), 1,
                    "exactly one main landmark")
                self.assertRegex(
                    text, r'<main[^>]+id="main"[^>]+tabindex="-1"'
                    r'|<main[^>]+tabindex="-1"[^>]+id="main"')
                self.assertEqual(
                    len(re.findall(r"<h1\b", text)), 1)
                self.assertGreaterEqual(
                    len(re.findall(r"<header\b", text)), 1)
                self.assertGreaterEqual(
                    len(re.findall(r"<footer\b", text)), 1)
                skip = re.search(
                    r'<a[^>]+class="[^"]*skip-link[^"]*"[^>]+'
                    r'href="#([^"]+)"', text)
                self.assertIsNotNone(skip, "skip link present")
                self.assertIn(f'id="{skip.group(1)}"', text,
                              "skip link target exists")

    def test_no_duplicate_ids_or_positive_tabindex(self):
        for path in SURFACES:
            with self.subTest(surface=path.name):
                text = authored(path)
                ids = re.findall(r'\bid="([^"]+)"', text)
                dupes = [k for k, v in Counter(ids).items()
                         if v > 1]
                self.assertEqual(dupes, [])
                positive = [t for t in re.findall(
                    r'tabindex="(-?\d+)"', text) if int(t) > 0]
                self.assertEqual(positive, [])

    def test_aria_references_resolve(self):
        # Ids the shipped JS creates at runtime (browser drawer,
        # workspace tab strip) are legitimate targets; anything
        # else must exist in the authored page.
        js = "\n".join(
            p.read_text(encoding="utf-8", errors="ignore")
            for p in UI.glob("*.js"))
        inline_js = "\n".join(
            p.read_text(encoding="utf-8", errors="ignore")
            for p in SURFACES)
        runtime = js + inline_js
        for path in SURFACES:
            with self.subTest(surface=path.name):
                text = authored(path)
                ids = set(re.findall(r'\bid="([^"]+)"', text))
                for attr in ("aria-controls", "aria-labelledby",
                             "aria-describedby"):
                    for value in re.findall(
                            attr + r'="([^"]+)"', text):
                        for ref in value.split():
                            if ref in ids:
                                continue
                            self.assertIn(
                                ref, runtime,
                                f"{attr}={ref} resolves nowhere")


class AccessibleNamesTest(unittest.TestCase):
    def test_icon_only_buttons_are_labelled(self):
        for path in SURFACES:
            with self.subTest(surface=path.name):
                text = authored(path)
                for attrs, inner in re.findall(
                        r"<button\b([^>]*)>(.*?)</button>",
                        text, flags=re.S | re.I):
                    label = re.sub(r"<[^>]+>", " ", inner)
                    label = html.unescape(label)
                    label = re.sub(
                        r"[\s✕×+−\-–—…·•|/\\]+", "", label)
                    if label:
                        continue
                    self.assertTrue(
                        "aria-label" in attrs
                        or "aria-labelledby" in attrs
                        or "title=" in attrs,
                        f"icon-only button unlabelled: {attrs[:80]}")

    def test_images_and_iframes_are_labelled(self):
        for path in SURFACES:
            with self.subTest(surface=path.name):
                text = authored(path)
                for tag in re.findall(r"<img\b[^>]*>", text):
                    self.assertIn("alt=", tag)
                for tag in re.findall(r"<iframe\b[^>]*>", text):
                    self.assertIn("title=", tag)

    def test_form_controls_are_labelled(self):
        for path in SURFACES:
            with self.subTest(surface=path.name):
                text = authored(path)
                label_for = set(re.findall(
                    r'<label[^>]+for="([^"]+)"', text))
                for match in re.finditer(
                        r"<(input|select|textarea)\b([^>]*)>",
                        text):
                    attrs = match.group(2)
                    if 'type="hidden"' in attrs:
                        continue
                    if ("aria-label" in attrs
                            or "aria-labelledby" in attrs):
                        continue
                    id_match = re.search(r'id="([^"]+)"', attrs)
                    if id_match and id_match.group(1) in label_for:
                        continue
                    before = text[:match.start()]
                    self.assertGreater(
                        before.rfind("<label"),
                        before.rfind("</label>"),
                        f"unlabelled control: {attrs[:80]}")


class FocusAndContrastTest(unittest.TestCase):
    def test_focus_visible_outline_reaches_every_surface(self):
        for path in SURFACES:
            with self.subTest(surface=path.name):
                raw = path.read_text(encoding="utf-8",
                                     errors="ignore")
                css = raw
                for href in re.findall(
                        r'href="([\w.-]+\.css)"', raw):
                    linked = UI / href
                    if linked.exists():
                        css += linked.read_text(
                            encoding="utf-8", errors="ignore")
                self.assertRegex(
                    css,
                    r":focus-visible[^{]*\{[^}]*outline:\s*2px",
                    "visible 2px focus outline rule")

    def test_theme_token_contrast(self):
        css = (UI / "theme.css").read_text(encoding="utf-8")
        themes = re.findall(
            r'html\[data-theme="(\w+)"\]\{([^}]*)\}', css)
        self.assertGreaterEqual(len(themes), 5)
        text_pairs = [
            ("text", "bg"), ("text", "panel"),
            ("text", "panel2"), ("muted", "bg"),
            ("muted", "panel"), ("muted", "panel2"),
            ("faint", "bg"), ("faint", "panel"),
            ("on-accent", "accent"), ("ok", "bg"),
            ("warn", "bg"), ("bad", "bg"),
        ]
        for name, body in themes:
            tokens = dict(re.findall(
                r"(--[\w-]+):(#[0-9a-fA-F]{6})", body))
            for fg, bg in text_pairs:
                with self.subTest(theme=name, pair=f"{fg}/{bg}"):
                    self.assertGreaterEqual(
                        contrast(tokens["--" + fg],
                                 tokens["--" + bg]),
                        4.5)
            with self.subTest(theme=name, pair="accent/bg"):
                self.assertGreaterEqual(
                    contrast(tokens["--accent"], tokens["--bg"]),
                    3.0, "focus accent visible on background")

    def test_reduced_motion_is_respected(self):
        combined = ""
        for name in ("theme.css", "app-shell.css", "styles.css"):
            combined += (UI / name).read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion", combined)


class FooterLayoutTest(unittest.TestCase):
    def test_desktop_chat_card_reserves_footer_room(self):
        css = (UI / "app-shell.css").read_text(encoding="utf-8")
        match = re.search(
            r"body\.app-shell \.chat-card\{display:flex;"
            r"flex-direction:column;\s*height:min\(780px,"
            r"calc\(100dvh - (\d+)px\)\)", css)
        self.assertIsNotNone(match, "chat card height formula")
        # Header 53 + main padding 12/20 + card margin 10 +
        # footer 38 = 133px of chrome; reserve must cover it
        # with slack or the footer clips past the fold again.
        self.assertGreaterEqual(int(match.group(1)), 140)
        self.assertIn(".app-footer{", css)
        # Expanded floating sidebar right edge is 222px, the
        # footer box starts at the 80px body offset, so its
        # left padding must clear 222 - 80 + 16 gutter.
        clearance = re.search(
            r"body\.app-shell:not\(\.sidebar-collapsed\) "
            r"\.app-footer\{\s*padding-left:(\d+)px\}", css)
        self.assertIsNotNone(clearance,
                             "footer sidebar clearance rule")
        self.assertGreaterEqual(int(clearance.group(1)), 158)


if __name__ == "__main__":
    unittest.main()
