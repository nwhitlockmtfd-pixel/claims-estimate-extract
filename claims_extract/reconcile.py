"""Deterministic checks on an extracted estimate. No model involved.

The model reads; this file does the arithmetic. Anything that does not add up
becomes a flag for a person, with the page and line it came from.
"""
from __future__ import annotations

import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

from .schemas import Estimate, ExtractedLine, Flag, Severity, Totals

CENT = Decimal("0.01")
LINE_TOLERANCE = Decimal("0.05")  # estimates round each line; allow a nickel
TOTAL_TOLERANCE = Decimal("0.10")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def check_line_math(lines: Iterable[ExtractedLine]) -> list[Flag]:
    flags: list[Flag] = []
    for line in lines:
        expected_rcv = _money(line.quantity * line.unit_price + line.tax)
        if abs(expected_rcv - line.rcv) > LINE_TOLERANCE:
            flags.append(
                Flag(
                    code="line_rcv_mismatch",
                    severity=Severity.error,
                    message=(
                        f"{line.description}: {line.quantity} {line.unit} x {line.unit_price} + tax "
                        f"{line.tax} = {expected_rcv}, but the line shows RCV {line.rcv}"
                    ),
                    page=line.page,
                    line_number=line.line_number,
                )
            )
        expected_acv = _money(line.rcv - line.depreciation)
        if abs(expected_acv - line.acv) > LINE_TOLERANCE:
            flags.append(
                Flag(
                    code="line_acv_mismatch",
                    severity=Severity.error,
                    message=(
                        f"{line.description}: RCV {line.rcv} - depreciation {line.depreciation} = "
                        f"{expected_acv}, but the line shows ACV {line.acv}"
                    ),
                    page=line.page,
                    line_number=line.line_number,
                )
            )
        if line.depreciation > line.rcv:
            flags.append(
                Flag(
                    code="depreciation_exceeds_rcv",
                    severity=Severity.error,
                    message=f"{line.description}: depreciation {line.depreciation} is more than RCV {line.rcv}",
                    page=line.page,
                    line_number=line.line_number,
                )
            )
    return flags


def check_totals(lines: list[ExtractedLine], totals: Totals) -> list[Flag]:
    flags: list[Flag] = []
    sums = {
        "rcv_total": sum((l.rcv for l in lines), Decimal("0")),
        "depreciation_total": sum((l.depreciation for l in lines), Decimal("0")),
        "acv_total": sum((l.acv for l in lines), Decimal("0")),
    }
    for field, computed in sums.items():
        stated = getattr(totals, field)
        if stated is None:
            flags.append(
                Flag(code=f"missing_{field}", severity=Severity.warning,
                     message=f"The estimate does not show a {field.replace('_', ' ')}; lines add up to {_money(computed)}")
            )
        elif abs(stated - computed) > TOTAL_TOLERANCE:
            flags.append(
                Flag(
                    code=f"{field}_mismatch",
                    severity=Severity.error,
                    message=(
                        f"Stated {field.replace('_', ' ')} is {stated} but the extracted lines add up to "
                        f"{_money(computed)} (difference {_money(stated - computed)}). "
                        "A line may be missing, duplicated or misread."
                    ),
                )
            )
    if totals.acv_total is not None and totals.deductible is not None and totals.net_claim is not None:
        expected = _money(totals.acv_total - totals.deductible)
        if abs(expected - totals.net_claim) > TOTAL_TOLERANCE:
            flags.append(
                Flag(
                    code="net_claim_mismatch",
                    severity=Severity.error,
                    message=(
                        f"ACV total {totals.acv_total} - deductible {totals.deductible} = {expected}, "
                        f"but net claim shows {totals.net_claim}"
                    ),
                )
            )
    return flags


def check_duplicates(lines: list[ExtractedLine]) -> list[Flag]:
    seen: dict[tuple, list[ExtractedLine]] = defaultdict(list)
    for line in lines:
        key = ((line.section or "").lower(), line.description.lower(), line.quantity, line.unit_price)
        seen[key].append(line)
    flags = []
    for group in seen.values():
        if len(group) > 1:
            where = ", ".join(f"page {l.page} line {l.line_number or '?'}" for l in group)
            flags.append(
                Flag(
                    code="possible_duplicate",
                    severity=Severity.warning,
                    message=f"{group[0].description} appears {len(group)} times with the same quantity and price ({where})",
                    page=group[0].page,
                    line_number=group[0].line_number,
                )
            )
    return flags


def check_line_numbers(lines: list[ExtractedLine]) -> list[Flag]:
    numbers = sorted(l.line_number for l in lines if l.line_number is not None)
    if len(numbers) < 2:
        return []
    missing = sorted(set(range(numbers[0], numbers[-1] + 1)) - set(numbers))
    if not missing:
        return []
    shown = ", ".join(str(n) for n in missing[:15])
    return [
        Flag(code="line_number_gap", severity=Severity.warning,
             message=f"Line numbers skip {shown}; a row may not have been captured")
    ]


def check_header(estimate: Estimate) -> list[Flag]:
    flags = []
    for field in ("claim_number", "date_of_loss", "insured_name"):
        if not getattr(estimate.header, field):
            flags.append(
                Flag(code=f"missing_{field}", severity=Severity.warning,
                     message=f"No {field.replace('_', ' ')} was found on the estimate")
            )
    return flags


_WORD = re.compile(r"[a-z0-9]+")


def _amount_forms(value: Decimal) -> set[str]:
    plain = f"{_money(value):.2f}"
    return {plain, f"{_money(value):,.2f}"}


def check_grounding(lines: list[ExtractedLine], page_text: dict[int, str]) -> list[Flag]:
    """Every extracted line must be traceable to the text of its page.

    Only runs for pages that have a text layer. Scanned pages cannot be checked
    this way, so they are flagged for a visual check by the caller instead.
    """
    flags = []
    for line in lines:
        text = page_text.get(line.page)
        if text is None:
            continue
        haystack = text.lower()
        compact = haystack.replace(",", "")
        words = _WORD.findall(line.description.lower())
        found = sum(1 for w in words if w in haystack)
        description_ok = not words or found / len(words) >= 0.6
        amount_ok = any(form.replace(",", "") in compact for form in _amount_forms(line.rcv))
        if not (description_ok and amount_ok):
            what = "description" if not description_ok else f"RCV amount {line.rcv}"
            flags.append(
                Flag(
                    code="not_found_on_page",
                    severity=Severity.error,
                    message=f"{line.description}: the {what} does not appear in the text of page {line.page}",
                    page=line.page,
                    line_number=line.line_number,
                )
            )
    return flags


def reconcile(estimate: Estimate) -> list[Flag]:
    flags: list[Flag] = []
    flags += check_header(estimate)
    flags += check_line_math(estimate.line_items)
    flags += check_totals(estimate.line_items, estimate.totals)
    flags += check_duplicates(estimate.line_items)
    flags += check_line_numbers(estimate.line_items)
    return flags
