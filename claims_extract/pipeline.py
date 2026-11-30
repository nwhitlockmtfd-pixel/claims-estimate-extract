"""PDF in, reviewed-or-flagged estimate out."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from .extractor import DEFAULT_MODEL, extract_page
from .pdf_reader import read_pdf
from .reconcile import check_grounding, reconcile
from .schemas import Estimate, ExtractedLine, Flag, Header, Severity, Totals


def _merge_header(target: Header, new: Optional[Header]) -> None:
    if new is None:
        return
    for field in Header.model_fields:
        if getattr(target, field) is None and getattr(new, field):
            setattr(target, field, getattr(new, field))


def finalize(estimate: Estimate, extra_flags: Optional[list[Flag]] = None) -> Estimate:
    """Run the arithmetic checks and decide whether a person has to look."""
    estimate.flags = list(extra_flags or []) + reconcile(estimate)
    estimate.needs_review = any(f.severity in (Severity.error, Severity.warning) for f in estimate.flags)
    return estimate


def extract_estimate(pdf_path: str | Path, client: Any, *, model: str = DEFAULT_MODEL, **page_options: Any) -> Estimate:
    pages = read_pdf(pdf_path)
    estimate = Estimate(source_file=Path(pdf_path).name, page_count=len(pages), model_used=model)
    flags: list[Flag] = []
    page_text: dict[int, str] = {}

    for page in pages:
        result = extract_page(page, client, model=model, **page_options)
        if not result.ok:
            estimate.failed_pages.append(page.number)
            flags.append(
                Flag(code="page_not_extracted", severity=Severity.error, page=page.number,
                     message=f"Page {page.number} was not extracted: {result.error}. Enter it by hand.")
            )
            continue

        data = result.extraction
        if data.unreadable:
            estimate.failed_pages.append(page.number)
            flags.append(
                Flag(code="page_unreadable", severity=Severity.error, page=page.number,
                     message=f"Page {page.number} could not be read reliably. {data.notes or ''}".strip())
            )
            continue

        if page.has_text:
            page_text[page.number] = page.text
        elif data.line_items:
            flags.append(
                Flag(code="scanned_page", severity=Severity.warning, page=page.number,
                     message=f"Page {page.number} is a scan and was read visually; compare its lines against the original.")
            )
        if data.notes:
            flags.append(Flag(code="model_note", severity=Severity.info, page=page.number, message=data.notes))

        _merge_header(estimate.header, data.header)
        estimate.line_items += [ExtractedLine(page=page.number, **item.model_dump()) for item in data.line_items]
        if data.totals is not None:
            for field in Totals.model_fields:
                value = getattr(data.totals, field)
                if value is not None:
                    setattr(estimate.totals, field, value)

    flags += check_grounding(estimate.line_items, page_text)
    return finalize(estimate, flags)
