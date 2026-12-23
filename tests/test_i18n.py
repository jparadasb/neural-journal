"""Every visible Spanish text needs a translation in each other language."""

import re
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).parents[1] / "services/api/web"
STRING = r"'((?:[^'\\]|\\.)+)'"
# Names, units and codes that are the same in every language.
SAME = {"Neural Journal", ".env", "ADMIN_TOKEN", "‹", "–"}


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.texts, self.hidden = set(), 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("style", "script", "title") or attrs.get("translate") == "no":
            self.hidden = 1
        if attrs.get("aria-label"):
            self.texts.add(attrs["aria-label"])

    def handle_endtag(self, tag):
        self.hidden = 0

    def handle_data(self, data):
        text = data.strip()
        # Scale and window choices such as ±50 and 10 s have no words.
        if text and not self.hidden and re.search(r"[^\W\d_]{2}", text):
            self.texts.add(text)


def dictionaries():
    source = (WEB / "i18n.js").read_text()
    names = re.findall(r"(\w+): " + STRING, source.split("\n", 5)[3])
    found = {}
    for code, _ in names:
        block = re.search(
            rf"^  {code}: {{\n(.*?)^  }},", source, re.MULTILINE | re.DOTALL
        )[1]
        pairs = re.findall(rf"^    {STRING}: {STRING},$", block, re.MULTILINE)
        assert len(pairs) == len(dict(pairs)), "repeated text"
        found[code] = dict(pairs)
    return found


def used():
    page = Page()
    page.feed((WEB / "portal.html").read_text())
    texts = page.texts - SAME
    for path in WEB.glob("*.js"):
        texts |= set(re.findall(rf"\btr\({STRING}", path.read_text()))
    return texts


def test_translations_are_complete():
    texts, found = used(), dictionaries()
    assert set(found) == {"es", "en"}
    for code in set(found) - {"es"}:
        assert texts - set(found[code]) == set(), code
        assert set(found[code]) - texts == set(), f"unused in {code}"


def test_translations_keep_placeholders():
    for pairs in dictionaries().values():
        for text, translated in pairs.items():
            slots = [sorted(re.findall(r"{\w+}", s)) for s in (text, translated)]
            assert slots[0] == slots[1], text


def test_every_word_goes_through_the_dictionary():
    """Catch new Spanish text, which usually has an accent, left out of tr()."""
    for path in WEB.glob("*.js"):
        if path.name in ("i18n.js", "sw.js"):
            continue
        source = re.sub(r"^\s*//.*$", "", path.read_text(), flags=re.MULTILINE)
        source = re.sub(rf"\btr\({STRING}", "", source)
        assert re.findall(r"['`][^'`\n]*[áéíóúñ¿¡«][^'`\n]*['`]", source) == []
