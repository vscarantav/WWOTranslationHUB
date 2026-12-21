"""TranslationID placement shared by the IMSCC and Canvas HTML writers."""

import re
from html.parser import HTMLParser

from bs4 import BeautifulSoup, Comment, Tag

from core.translation_id_registry import VISIBLE_MARKER_RE


DIV_ID_TYPES = {"Page", "Quiz", "Syllabus", "Assignment", "Discussion", "Announcement"}
OPEN_TAG = re.compile(r"""<(?:[^'">]|"[^"]*"|'[^']*')*>""")


def _legacy_paragraph(tag):
    return tag.name == "p" and VISIBLE_MARKER_RE.fullmatch(tag.get_text().strip())


def has_html_marker(content, translation_id, *, include_div):
    """Match an imported item even if its localized title and slug changed."""
    if translation_id.casefold() not in content.casefold():
        return False
    soup = BeautifulSoup(content, "html.parser")
    for tag in (soup.body or soup).find_all(["div", "p"] if include_div else "p"):
        marker = (VISIBLE_MARKER_RE.fullmatch(tag.get("id", "").strip())
                  if tag.name == "div" else _legacy_paragraph(tag))
        if marker and marker[1].upper() == translation_id.upper():
            return True
    return False


def _offset(content, line, column):
    # html.parser gives the opening '<' position. Edit the original source to
    # preserve entities, quoted attributes, comments and inline scripts.
    start = 0
    for _ in range(line - 1):
        start = content.index("\n", start) + 1
    return start + column


class _BodyEndParser(HTMLParser):
    """Locate the real closing body, ignoring lookalikes in scripts and comments."""

    end = None

    def handle_endtag(self, tag):
        if tag == "body" and self.end is None:
            self.end = self.getpos()


def with_content_div(content, translation_id, retired_ids=()):
    """Return HTML with exactly one outer content div carrying the registered ID."""
    marker = f"TranslationID: {translation_id}"
    soup = BeautifulSoup(content, "html.parser")
    body = soup.body
    if soup.html and body is None:
        raise ValueError("HTML document has no body for its Translation ID.")
    root = body if body is not None else soup
    ids = [value.upper() for value in VISIBLE_MARKER_RE.findall(content)]
    if len(ids) > 1:
        raise ValueError("Multiple Translation ID markers found.")
    if ids and ids[0] != translation_id and ids[0] not in retired_ids:
        raise ValueError(f"Different Translation ID marker found: {ids[0]}.")

    if ids:
        paragraph = next((p for p in root.find_all("p") if _legacy_paragraph(p)), None)
        if paragraph is not None:
            start = _offset(content, paragraph.sourceline, paragraph.sourcepos)
            opening = OPEN_TAG.match(content, start)
            end = re.match(r"\s*TranslationID:\s*[A-Z0-9]+-[A-Z]{2}-\d{3}\s*</p\s*>",
                           content[opening.end():], re.IGNORECASE)
            if not end:
                raise ValueError("Legacy Translation ID paragraph contains additional markup.")
            return with_content_div(content[:start] + content[opening.end() + end.end():],
                                    translation_id, retired_ids)

    nodes = [node for node in root.contents if not isinstance(node, Comment)
             and (isinstance(node, Tag) or str(node).strip())]
    trailing_script = None
    while nodes and getattr(nodes[-1], "name", None) == "script":
        trailing_script = nodes.pop()

    outer = nodes[0] if len(nodes) == 1 and getattr(nodes[0], "name", None) == "div" else None
    if outer is not None:
        current = outer.get("id")
        if current in (marker, f"TranslationID:{translation_id}") and ids == [translation_id]:
            return content
        start = _offset(content, outer.sourceline, outer.sourcepos)
        if current is None and not ids:
            after_name = start + len("<div")
            return content[:after_name] + f' id="{marker}"' + content[after_name:]
        if current and VISIBLE_MARKER_RE.fullmatch(current) and ids:
            opening = OPEN_TAG.match(content, start)
            updated = VISIBLE_MARKER_RE.sub(marker, opening.group())
            return content[:start] + updated + content[opening.end():]
    if ids:
        raise ValueError("Existing Translation ID is outside the outer content div or legacy paragraph.")

    start, end = 0, len(content)
    if body is not None:
        parser = _BodyEndParser()
        parser.feed(content)
        if parser.end is None:
            raise ValueError("HTML document has no closing body.")
        start = OPEN_TAG.match(content, _offset(content, body.sourceline, body.sourcepos)).end()
        end = _offset(content, *parser.end)
    if trailing_script is not None:
        end = _offset(content, trailing_script.sourceline, trailing_script.sourcepos)
    return content[:start] + f'<div id="{marker}">' + content[start:end] + "</div>" + content[end:]
