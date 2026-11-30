"""Split a PDF into pages and decide, per page, whether it has real text."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader, PdfWriter

# Below this many characters a page is treated as a scan and sent as an image.
MIN_TEXT_CHARS = 40


@dataclass(frozen=True)
class Page:
    number: int  # 1-based, matching what a person sees in a PDF viewer
    text: str
    pdf_bytes: bytes  # this page alone, for pages that have to be read visually

    @property
    def has_text(self) -> bool:
        return len(self.text.strip()) >= MIN_TEXT_CHARS


def _page_text(page) -> str:
    """Layout mode keeps each estimate row on one line; fall back to plain text."""
    for options in ({"extraction_mode": "layout"}, {}):
        try:
            text = page.extract_text(**options) or ""
        except Exception:  # a broken content stream should not sink the whole file
            continue
        if text.strip():
            return text
    return ""


def read_pdf(path: str | Path) -> list[Page]:
    reader = PdfReader(str(path))
    pages: list[Page] = []
    for index, page in enumerate(reader.pages):
        text = _page_text(page)
        writer = PdfWriter()
        writer.add_page(page)
        buffer = io.BytesIO()
        writer.write(buffer)
        pages.append(Page(number=index + 1, text=text, pdf_bytes=buffer.getvalue()))
    return pages
