"""Offline checks for the public documentation and its local assets."""
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from deploy.stack import paths

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


class Showcase(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in {"href", "src", "poster"}:
                self.links.append(value)
            elif key == "id":
                self.ids.add(value)


class DeliveryTests(unittest.TestCase):
    def local_link(self, source, link):
        parsed = urlsplit(link)
        if parsed.scheme or parsed.netloc:
            return
        path = (source.parent / unquote(parsed.path)).resolve() if parsed.path else source
        self.assertTrue(path.is_relative_to(ROOT) and path.exists(), link)
        if parsed.fragment and path.suffix == ".md":
            headings = re.findall(r"^#{1,6} (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
            anchors = {re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in headings}
            self.assertIn(unquote(parsed.fragment), anchors, link)

    def test_local_markdown_links(self):
        for source in (ROOT / "README.md", ROOT / "deploy/README.md", *DOCS.rglob("*.md")):
            text = source.read_text(encoding="utf-8")
            for link in re.findall(r"\]\(([^)\s]+)\)", text):
                with self.subTest(source=source, link=link):
                    self.local_link(source, link)

    def test_offline_showcase(self):
        source = DOCS / "showcase.html"
        page = Showcase()
        page.feed(source.read_text(encoding="utf-8"))
        self.assertIn("demo/docpilot.mp4", page.links)
        for link in page.links:
            with self.subTest(link=link):
                self.assertFalse(urlsplit(link).scheme or urlsplit(link).netloc)
                self.local_link(source, link)
                if link.startswith("#"):
                    self.assertIn(link[1:], page.ids)

    def test_diagram_labels_and_markers(self):
        for filename in ("architecture.svg", "er.svg"):
            root = ElementTree.parse(DOCS / filename).getroot()
            self.assertTrue(root.findtext("{*}title"))
            self.assertTrue(root.findtext("{*}desc"))
            ids = {node.get("id") for node in root.iter()}
            for node in root.iter():
                if marker := node.get("marker-end"):
                    self.assertIn(marker.removeprefix("url(#").removesuffix(")"), ids)

    def test_model_manifest_in_install_guide(self):
        guide = (ROOT / "deploy/README.md").read_text(encoding="utf-8")
        for name, digest in paths.WEIGHTS.items():
            self.assertTrue(any(name in line and digest in line for line in guide.splitlines()), name)
